<script setup>
/**
 * 馆藏布局页。
 *
 * 一句话职责：把「这本书在哪」变成一个能看、能点、能走过去的位置。
 *
 * 三个信息层级：
 *   1. 楼层 —— 四层竖向堆叠（整馆视角）或单层细看；
 *   2. 分类区 —— 图例里每一行就是一段书架，点它就高亮；
 *   3. 具体架 —— 索书号解析出来的区间；线上模式还能拿到精确架号。
 *
 * 定位精度是分级的，页面必须把这一点说清楚：本地馆藏只有索书号，
 * 所以默认只能到「四楼 · T-TN 区（42–49 架）」。把区间插值成某个具体架号
 * 看起来更"智能"，但那是在编造馆藏事实，不能做。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '../api/client'
import { getLayout, getLayoutStats, locateBook } from '../api/layout'
import AppIcon from '../components/common/AppIcon.vue'
import LayoutScene from '../components/layout-map/LayoutScene.vue'

const route = useRoute()
const router = useRouter()

const layout = ref(null)
const stats = ref(null)
const loading = ref(true)
const error = ref('')
const locating = ref(false)
const callNoInput = ref('')
const activeLevel = ref(2)
const mode = ref('floor')
const result = ref(null)
const selected = ref(null)
const viewAngle = ref('iso')
const resetSignal = ref(0)

const floors = computed(() => layout.value?.floors || [])
const legend = computed(() => layout.value?.legend || [])
const activeFloor = computed(() => floors.value.find((item) => item.level === activeLevel.value) || null)
const floorLegend = computed(() => legend.value.filter((item) => item.floor === activeLevel.value))

const countOf = (key) => stats.value?.zones?.find((zone) => zone.key === key)?.count ?? null

/** 三维场景的悬停提示要按图例 key 直接查册数。 */
const zoneCounts = computed(() =>
  Object.fromEntries((stats.value?.zones || []).map((zone) => [zone.key, zone.count])),
)

/** 场景要高亮的区块与架号区间；`null` 表示不高亮。 */
const highlight = computed(() => {
  if (result.value?.matched) {
    return {
      blocks: result.value.blocks || [],
      shelves: result.value.shelves,
      shelf: result.value.shelf ?? null,
    }
  }
  if (selected.value?.kind === 'legend') {
    const item = selected.value.item
    const blocks = activeFloor.value?.blocks.filter((b) => b.legend === item.key).map((b) => b.id) || []
    return { blocks, shelves: { from: item.shelves[0], to: item.shelves[1] }, shelf: null }
  }
  if (selected.value?.kind === 'shelf') {
    return {
      blocks: [selected.value.block.id],
      shelves: { from: selected.value.number, to: selected.value.number },
      shelf: selected.value.number,
    }
  }
  return null
})

function formatCount(value) {
  if (value === null || value === undefined) return ''
  if (value >= 10000) return `${(value / 10000).toFixed(1)} 万册`
  return `${value} 册`
}

/** 定位一个索书号：切楼层、给高亮、把结果写进侧栏。 */
async function locate(raw, shelfText = '') {
  const callNo = (raw || '').trim()
  if (!callNo) return
  locating.value = true
  error.value = ''
  try {
    const data = await locateBook({ callNo, shelfText })
    result.value = data
    selected.value = null
    if (data.matched) {
      activeLevel.value = data.floor
      mode.value = 'floor'
      // 深链可分享：刷新或把链接发给同学都能落到同一层同一区。
      const query = { ...route.query, call_no: callNo }
      if (shelfText) query.shelf = shelfText
      else delete query.shelf
      router.replace({ query })
    }
  } catch (e) {
    error.value = extractErrorMessage(e, '定位失败，请稍后重试')
  } finally {
    locating.value = false
  }
}

function pickLegend(item) {
  result.value = null
  selected.value = { kind: 'legend', item }
  activeLevel.value = item.floor
  mode.value = 'floor'
}

function onSelectShelf(payload) {
  result.value = null
  selected.value = { kind: 'shelf', number: payload.number, block: payload.block, floor: payload.floor }
  activeLevel.value = payload.floor
}

function onSelectBlock(block) {
  const item = legend.value.find((entry) => entry.key === block.legend)
  if (item) pickLegend(item)
}

function switchFloor(level) {
  activeLevel.value = level
  mode.value = 'floor'
  selected.value = null
  result.value = null
  // 楼层也写进地址：把「看三楼」这个状态发给同学，打开就是同一层。
  router.replace({ query: { ...route.query, floor: String(level) } })
}

function resetView() {
  selected.value = null
  result.value = null
  mode.value = 'floor'
  // 页面按钮叫「重置视角」，就得真的把相机拉回预设，而不只是清掉选中态。
  resetSignal.value += 1
}

const resultTitle = computed(() => {
  if (selected.value?.kind === 'shelf') return `${selected.value.number} 架`
  if (selected.value?.kind === 'legend') return selected.value.item.label
  if (result.value?.matched) return result.value.legend?.label || ''
  return ''
})

onMounted(async () => {
  try {
    layout.value = await getLayout()
    const first = floors.value[0]?.level ?? 2
    const wanted = Number(route.query.floor)
    activeLevel.value = floors.value.some((item) => item.level === wanted) ? wanted : first
    const deep = typeof route.query.call_no === 'string' ? route.query.call_no : ''
    if (deep) {
      const shelfText = typeof route.query.shelf === 'string' ? route.query.shelf : ''
      callNoInput.value = deep
      await locate(deep, shelfText)
    }
  } catch (e) {
    error.value = extractErrorMessage(e, '布局数据加载失败，请稍后重试')
  } finally {
    loading.value = false
  }
  // 册数只用于在图例上标体量，加载失败不影响主功能。
  getLayoutStats()
    .then((data) => {
      stats.value = data
    })
    .catch(() => {})
})

// 整馆视角的意义是看四层关系；俯视会把层高压成零，四层完全重叠成一张平面图。
// 主动切到整馆时自动回到轴测。
watch(mode, (value) => {
  if (value === 'building' && viewAngle.value === 'top') viewAngle.value = 'iso'
})

// 从书目详情页点「在平面图上定位」进来时只改查询串，页面不会重新挂载。
watch(
  () => route.query.call_no,
  (value) => {
    if (typeof value === 'string' && value && value !== result.value?.call_no) {
      const shelfText = typeof route.query.shelf === 'string' ? route.query.shelf : ''
      callNoInput.value = value
      locate(value, shelfText)
    }
  },
)
</script>

<template>
  <div class="layout-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">特色服务 · 馆藏布局</p>
        <h1>馆藏布局</h1>
        <p class="page-subtitle">四层平面按分类与书架编号建模，输入索书号即可定位到所在楼层与书架区段</p>
      </div>
      <button class="btn btn-secondary btn-sm" type="button" @click="resetView">重置视角</button>
    </header>

    <div v-if="loading" class="status-msg" role="status">正在加载布局…</div>
    <div v-else-if="error && !layout" class="status-msg error" role="alert">{{ error }}</div>

    <div v-else class="layout-body">
      <section class="map-panel">
        <div class="map-toolbar">
          <div class="floor-tabs" role="tablist" aria-label="楼层">
            <button
              v-for="floor in floors"
              :key="floor.level"
              type="button"
              role="tab"
              :aria-selected="mode === 'floor' && activeLevel === floor.level"
              :class="{ active: mode === 'floor' && activeLevel === floor.level }"
              @click="switchFloor(floor.level)"
            >
              {{ floor.level }}F
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'building'"
              :class="{ active: mode === 'building' }"
              @click="mode = 'building'"
            >
              整馆
            </button>
          </div>

          <form class="callno-form" @submit.prevent="locate(callNoInput)">
            <AppIcon name="search" :size="15" />
            <input
              v-model="callNoInput"
              type="text"
              placeholder="输入索书号，如 TM1/16"
              aria-label="索书号"
              spellcheck="false"
            />
            <button class="btn btn-primary btn-sm" type="submit" :disabled="locating">
              {{ locating ? '定位中…' : '定位' }}
            </button>
          </form>
        </div>

        <div class="map-stage">
          <LayoutScene
            :floors="floors"
            :legend="legend"
            :active-level="activeLevel"
            :mode="mode"
            :highlight="highlight"
            :zone-counts="zoneCounts"
            :view-angle="viewAngle"
            :reset-signal="resetSignal"
            @select-shelf="onSelectShelf"
            @select-block="onSelectBlock"
          />
          <div class="view-switch" role="group" aria-label="视角">
            <button
              type="button"
              :class="{ active: viewAngle === 'iso' }"
              :aria-pressed="viewAngle === 'iso'"
              @click="viewAngle = 'iso'"
            >
              轴测
            </button>
            <button
              type="button"
              :class="{ active: viewAngle === 'top' }"
              :aria-pressed="viewAngle === 'top'"
              @click="viewAngle = 'top'"
            >
              俯视
            </button>
          </div>
        </div>

        <p class="map-hint">
          <AppIcon name="info" :size="13" />
          拖拽旋转、滚轮缩放；悬停看分区详情，点击书架或色块选中定位
        </p>
      </section>

      <aside class="map-side">
        <div v-if="result" class="result-card" :class="{ miss: !result.matched }">
          <template v-if="result.matched">
            <p class="result-callno">{{ result.call_no }}</p>
            <p class="result-where">
              <strong>{{ result.floor_name }}</strong>
              <span class="result-dot">·</span>
              <span>{{ result.legend?.label }}</span>
            </p>
            <p class="result-shelf">
              <span class="shelf-tag" :style="{ background: result.legend?.color }">
                {{ result.shelf ? `${result.shelf} 架` : `${result.shelves?.from}–${result.shelves?.to} 架` }}
              </span>
              <span class="result-source">
                {{ result.source === 'opac-shelf' ? '按馆藏地原文' : '按分类区间' }}
              </span>
            </p>
            <p class="result-note">
              {{
                result.source === 'opac-shelf'
                  ? '架位来自线上目录的馆藏地记录。'
                  : '本地馆藏只记录了索书号，可定位到这一区段的书架；到架位后再按索书号顺序查找。'
              }}
            </p>
          </template>
          <template v-else>
            <p class="result-callno">{{ result.call_no || '未输入索书号' }}</p>
            <p class="result-note">{{ result.message || '这个索书号不在馆藏布局内。' }}</p>
          </template>
        </div>

        <div v-else-if="selected" class="result-card">
          <p class="result-callno">{{ resultTitle }}</p>
          <p class="result-where">
            <strong>{{ activeFloor?.name }}</strong>
            <template v-if="selected.kind === 'legend'">
              <span class="result-dot">·</span>
              <span>书架 {{ selected.item.shelves[0] }}–{{ selected.item.shelves[1] }} 架</span>
            </template>
            <template v-else>
              <span class="result-dot">·</span>
              <span>{{ selected.block.legend }} 类第 {{ selected.number }} 架</span>
            </template>
          </p>
          <p v-if="selected.kind === 'legend' && countOf(selected.item.key) !== null" class="result-note">
            在馆约 {{ formatCount(countOf(selected.item.key)) }}。
          </p>
        </div>

        <div class="legend-card">
          <p class="legend-title">
            {{ mode === 'building' ? '全馆分类' : `${activeFloor?.name || ''}分类` }}
          </p>
          <p v-if="mode === 'building'" class="legend-sub">点击任一项会切到它所在楼层并高亮</p>
          <ul v-else class="legend-list">
            <li v-for="item in floorLegend" :key="item.key">
              <button
                type="button"
                class="legend-row"
                :class="{ active: selected?.kind === 'legend' && selected.item.key === item.key }"
                @click="pickLegend(item)"
              >
                <span class="legend-swatch" :style="{ background: item.color }"></span>
                <span class="legend-code">{{ item.key }}</span>
                <span class="legend-label">{{ item.label }}</span>
                <span class="legend-range">{{ item.shelves[0] }}–{{ item.shelves[1] }}</span>
              </button>
            </li>
          </ul>
          <ul v-if="mode === 'building'" class="legend-list">
            <li v-for="item in legend" :key="item.key">
              <button type="button" class="legend-row" @click="pickLegend(item)">
                <span class="legend-swatch" :style="{ background: item.color }"></span>
                <span class="legend-code">{{ item.key }}</span>
                <span class="legend-label">{{ item.label }}</span>
                <span class="legend-range">{{ item.floor }}F</span>
              </button>
            </li>
          </ul>
        </div>

        <p class="map-source">
          布局数据依据
          <a :href="layout?.source" target="_blank" rel="noopener">{{ layout?.source_title }}</a>
          。
        </p>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.layout-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* 全局 .page-head 只定义了标题字号；本页把操作按钮摆到标题右侧，
   免得它自己掉到标题下方占一整行。窄屏允许换行。 */
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.layout-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: var(--space-4);
  align-items: start;
}

.map-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

/* 画布高度是产品参数，不是内容撑出来的：平面图需要有足够的高度才看得清楼层关系。
   窄屏收到 420px，桌面按视口高度给到 700px 上限。 */
.map-stage {
  position: relative;
  height: clamp(380px, 54vh, 620px);
}

/* 视角切换属于画布控件，浮在右下角，不占工具栏也不遮住罗盘标签。 */
.view-switch {
  position: absolute;
  right: 14px;
  bottom: 14px;
  z-index: 5;
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border: 1px solid rgb(255 255 255 / 14%);
  border-radius: var(--radius-full);
  background: rgb(28 29 31 / 88%);
}

.view-switch button {
  padding: 5px 12px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--dh-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.view-switch button:hover {
  color: var(--dh-text-scene);
}

.view-switch button.active {
  background: rgb(255 255 255 / 12%);
  color: var(--dh-text-scene);
  font-weight: var(--weight-semibold);
}

.map-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.floor-tabs {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-inset);
}

.floor-tabs button {
  padding: 5px 14px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.floor-tabs button:hover {
  color: var(--color-text);
}

.floor-tabs button.active {
  background: var(--color-surface);
  color: var(--color-text);
  font-weight: var(--weight-semibold);
  box-shadow: 0 0 0 1px var(--color-border);
}

.callno-form {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 3px 3px 3px 12px;
  border: 1px solid var(--color-border-input);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  transition: box-shadow var(--transition-fast);
}

.callno-form:focus-within {
  box-shadow: 0 0 0 3px var(--color-primary-ring);
}

.callno-form input {
  width: 180px;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
}

.map-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

/* 侧栏 */
.map-side {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.result-card {
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-left: 2px solid var(--color-primary);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.result-card.miss {
  border-left-color: var(--color-error);
}

.result-callno {
  margin: 0 0 var(--space-1);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  color: var(--color-text-muted);
  overflow-wrap: anywhere;
}

.result-where {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  margin: 0 0 var(--space-2);
  font-size: var(--text-base);
  color: var(--color-text);
  line-height: 1.5;
}

.result-where strong {
  font-weight: var(--weight-semibold);
}

.result-dot {
  color: var(--color-text-muted);
}

.result-shelf {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
}

.shelf-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: var(--radius-full);
  color: var(--dh-text-on-dark);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  font-variant-numeric: tabular-nums;
}

.result-source {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.result-note {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.7;
}

.legend-card {
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.legend-title {
  margin: 0 0 var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  font-weight: var(--weight-semibold);
  letter-spacing: var(--tracking-label);
}

.legend-sub {
  margin: -6px 0 var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.legend-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 420px;
  overflow-y: auto;
}

.legend-row {
  display: grid;
  grid-template-columns: 10px 46px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  text-align: left;
  cursor: pointer;
  transition: background var(--transition-fast);
}

.legend-row:hover {
  background: var(--color-bg-subtle);
}

.legend-row.active {
  background: var(--color-inset);
  color: var(--color-text);
}

.legend-swatch {
  width: 10px;
  height: 10px;
  border-radius: 3px;
}

.legend-code {
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.legend-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.legend-range {
  color: var(--color-text-muted);
  font-variant-numeric: tabular-nums;
}

.map-source {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.7;
}

.map-source a {
  color: var(--color-primary-text);
  text-decoration: underline;
}

@media (max-width: 1023px) {
  .layout-body {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .map-toolbar {
    flex-direction: column;
    align-items: stretch;
  }

  .callno-form input {
    width: 100%;
  }

  .floor-tabs {
    justify-content: space-between;
  }
}
</style>
