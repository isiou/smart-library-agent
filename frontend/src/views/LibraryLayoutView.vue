<script setup>
/** 馆藏布局页（v5.1 直角化手动描点模型） */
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
const holdingInput = ref('')
const activeShelfNumber = ref('')
const activeLevel = ref(2)
const mode = ref('floor')
const result = ref(null)
const selectedZone = ref(null)
const selectedFeature = ref(null)
const viewAngle = ref('iso')
const resetSignal = ref(0)

const floors = computed(() => layout.value?.floors || [])
const activeFloor = computed(() => floors.value.find((item) => item.level === activeLevel.value) || null)
const activeZones = (floor) => (floor?.zones || []).filter((zone) => (zone.feature_ids || []).length)
const floorZones = computed(() => activeZones(activeFloor.value))
const allZones = computed(() =>
  floors.value.flatMap((floor) => activeZones(floor).map((zone) => ({ ...zone, floor: floor.level }))),
)

const zoneCounts = computed(() =>
  Object.fromEntries((stats.value?.zones || []).map((zone) => [zone.key, zone.count])),
)

/** featuresZone信息 */
function featuresOfZone(zone, floor) {
  if (!zone || !floor) return []
  const ids = new Set(zone.feature_ids || [])
  return (floor.features || []).filter((feature) => ids.has(feature.id))
}

const selectedZoneFeatures = computed(() => featuresOfZone(selectedZone.value, activeFloor.value))

const highlight = computed(() => {
  if (result.value?.matched && result.value.floor != null) {
    return {
      floor: result.value.floor,
      zoneId: result.value.zone_id,
      zoneLabel: result.value.zone_label || '',
      featureIds: result.value.feature_ids || [],
      anchors: (result.value.anchors || []).map((anchor) => ({
        featureId: anchor.feature_id,
        label: anchor.label,
        anchorUV: anchor.anchor_uv,
      })),
      rackLabel: result.value.rack_label,
      status: result.value.status,
      focusFeatureId: null,
      featureType: null,
    }
  }
  if (selectedFeature.value) {
    const feature = selectedFeature.value
    return {
      floor: activeLevel.value,
      zoneId: feature.semantic_zone_id,
      zoneLabel: selectedZone.value?.short_label || selectedZone.value?.label || feature.label,
      featureIds: [feature.id],
      anchors: feature.anchor_uv
        ? [{ featureId: feature.id, label: feature.label, anchorUV: feature.anchor_uv }]
        : [],
      rackLabel: null,
      status: 'selected-feature',
      focusFeatureId: feature.id,
      featureType: feature.type,
    }
  }
  if (selectedZone.value) {
    const features = selectedZoneFeatures.value
    return {
      floor: activeLevel.value,
      zoneId: selectedZone.value.id,
      zoneLabel: selectedZone.value.short_label || selectedZone.value.label,
      featureIds: features.map((feature) => feature.id),
      anchors: features
        .filter((feature) => feature.anchor_uv)
        .map((feature) => ({
          featureId: feature.id,
          label: feature.label,
          anchorUV: feature.anchor_uv,
        })),
      rackLabel: null,
      status: 'selected-zone',
      focusFeatureId: null,
      featureType: null,
    }
  }
  return null
})

const statusTone = computed(() => {
  switch (result.value?.status) {
    case 'catalogue_exact_floor_and_rack':
      return 'good'
    case 'catalogue_floor_only':
      return 'partial'
    case 'legacy_class_fallback':
      return 'caution'
    case 'staff_assisted':
      return 'attention'
    default:
      return 'muted'
  }
})

const sourceLabel = computed(() => {
  switch (result.value?.source) {
    case 'catalogue-location':
      return '馆藏目录'
    case 'class-fallback':
      return '分类号'
    case 'staff-assisted':
      return '馆藏地类型'
    default:
      return '未确定'
  }
})

const resultTitle = computed(() => {
  if (!result.value?.matched) return ''
  if (result.value.status === 'staff_assisted') return '服务台协助'
  return result.value.zone_label || result.value.legend?.label || '楼层已确定'
})

const resultAnchorCount = computed(() => result.value?.anchors?.length || 0)

const selectedCount = computed(() => {
  if (!selectedZone.value) return null
  return zoneCounts.value[selectedZone.value.id] ?? null
})

const selectedCountMeaningful = computed(
  () =>
    selectedCount.value !== null &&
    (selectedCount.value > 0 || Boolean(selectedZone.value?.class_codes?.length)),
)

/** 格式化统计信息 */
function formatCount(value) {
  if (value === null || value === undefined) return ''
  if (value >= 10000) return `${(value / 10000).toFixed(1)} 万册`
  return `${value} 册`
}

/** zoneCode信息 */
function zoneCode(zone) {
  const label = zone.short_label || zone.label || ''
  if (/备考/.test(label)) return '备考'
  if (/报纸|过报/.test(label)) return '报'
  if (/现刊|过刊|合订|期刊/.test(label)) return '刊'
  const match = label.match(/^([A-Z][A-Z0-9/\-–]*?)(?:类|$)/)
  if (match) return match[1]
  const first = label.split(/[/、，,]/)[0].trim()
  if (first) return first.slice(0, 4)
  return zone.class_codes?.join('/') || '自定义'
}

/** shelfRange信息 */
function shelfRange(zone) {
  const text = (zone.shelf_range_text || '').trim()
  if (!text) return ''
  const match = text.match(/\d+\s*[–\-~至]\s*\d+|\d+/)
  if (!match) return ''
  const value = match[0].replace(/\s+/g, '')
  const bounds = value.split(/[–\-~至]/)
  return bounds.length === 2 && bounds[0] === bounds[1] ? bounds[0] : value
}

/** zoneRange信息 */
function zoneRange(zone) {
  const range = shelfRange(zone)
  return range ? `架 ${range}` : '—'
}

/** zoneMeta信息 */
function zoneMeta(zone, floor = null) {
  const pieces = []
  if (floor) pieces.push(`${floor}F`)
  const range = zoneRange(zone)
  if (range) pieces.push(range)
  return pieces.join(' · ')
}

/**
 * featureTypeLabel信息
 *
 * @param type 参数值
 *
 * @returns 处理结果
 */
function featureTypeLabel(type) {
  return (
    {
      'collection-shelf': '分类书架区',
      'periodical-shelf': '期刊架',
      'new-arrivals-display': '新书展示架',
      'study-zone': '备考空间',
      'shelf-cluster': '中庭书架组',
      'furniture-cluster': '中庭设施',
      'room-label': '房间',
      toilet: '卫生间',
      circulation: '楼梯/出入口',
      'service-point': '服务点',
    }[type] || '原图图元'
  )
}

/** 同步查询信息 */
function syncQuery(extra = {}) {
  const query = { floor: String(activeLevel.value) }
  if (extra.call_no) query.call_no = extra.call_no
  if (extra.shelf) query.shelf = extra.shelf
  if (extra.shelf_number) query.shelf_number = extra.shelf_number
  activeShelfNumber.value = extra.shelf_number || ''
  router.replace({ query })
}

let locateSeq = 0

/** 定位一个索书号或馆藏地；`shelfNumber` 是复本的具体架号/架号区间
 * @param raw 参数值
 * @param shelfText 参数值
 * @param shelfNumber 参数值
 */
async function locate(raw, shelfText = '', shelfNumber = '') {
  const callNo = (raw || '').trim()
  const holding = (shelfText || '').trim()
  const rackText = (shelfNumber || '').trim()
  if (!callNo && !holding) return
  const ticket = ++locateSeq
  locating.value = true
  error.value = ''
  try {
    const data = await locateBook({ callNo, shelfText: holding, shelfNumber: rackText })
    if (ticket !== locateSeq) return
    result.value = data
    selectedZone.value = null
    selectedFeature.value = null
    if (data.matched && floors.value.some((floor) => floor.level === data.floor)) {
      activeLevel.value = data.floor
      mode.value = 'floor'
    }
    syncQuery({ call_no: callNo, shelf: holding, shelf_number: rackText })
  } catch (e) {
    if (ticket === locateSeq) error.value = extractErrorMessage(e, '定位失败，请稍后重试')
  } finally {
    if (ticket === locateSeq) locating.value = false
  }
}

/** 抽取Zone信息 */
function pickZone(zone) {
  error.value = ''
  result.value = null
  selectedFeature.value = null
  selectedZone.value = zone
  if (zone.floor != null) activeLevel.value = zone.floor
  mode.value = 'floor'
  syncQuery()
}

/** 选择Feature信息 */
function onSelectFeature(payload) {
  error.value = ''
  result.value = null
  selectedFeature.value = payload.feature
  selectedZone.value = payload.zone
  activeLevel.value = payload.floor
  mode.value = 'floor'
  syncQuery()
}

/** switchFloor信息 */
function switchFloor(level) {
  error.value = ''
  activeLevel.value = level
  mode.value = 'floor'
  selectedZone.value = null
  selectedFeature.value = null
  result.value = null
  syncQuery()
}

/** 重置View信息 */
function resetView() {
  error.value = ''
  selectedZone.value = null
  selectedFeature.value = null
  result.value = null
  mode.value = 'floor'
  viewAngle.value = 'iso'
  resetSignal.value += 1
  syncQuery()
}

/**
 * 加载架位数据
 */
async function loadLayoutData() {
  loading.value = true
  error.value = ''
  try {
    layout.value = await getLayout()
    const first = floors.value[0]?.level ?? 2
    const wanted = Number(route.query.floor)
    activeLevel.value = floors.value.some((item) => item.level === wanted) ? wanted : first
    const deep = typeof route.query.call_no === 'string' ? route.query.call_no : ''
    const shelf = typeof route.query.shelf === 'string' ? route.query.shelf : ''
    const shelfNumber = typeof route.query.shelf_number === 'string' ? route.query.shelf_number : ''
    if (deep || shelf) {
      callNoInput.value = deep
      holdingInput.value = shelf
      await locate(deep, shelf, shelfNumber)
    }
  } catch (e) {
    error.value = extractErrorMessage(e, '布局数据加载失败，请稍后重试')
  } finally {
    loading.value = false
  }
  getLayoutStats()
    .then((data) => {
      stats.value = data
    })
    .catch((e) => {
      console.warn('布局统计加载失败', e)
    })
}

onMounted(loadLayoutData)

watch(mode, (value) => {
  if (value === 'building' && viewAngle.value === 'top') viewAngle.value = 'iso'
})

// 浏览器前进/后退或从同页链接改 ?floor= 时，页面不会重新挂载
watch(
  () => route.query.floor,
  (value) => {
    const level = Number(value)
    if (!floors.value.some((floor) => floor.level === level)) return
    if (level === activeLevel.value && mode.value === 'floor') return
    activeLevel.value = level
    mode.value = 'floor'
    selectedZone.value = null
    selectedFeature.value = null
    result.value = null
  },
)

watch(
  () => [route.query.call_no, route.query.shelf, route.query.shelf_number],
  ([callNo, shelf, shelfNumber]) => {
    const nextCall = typeof callNo === 'string' ? callNo : ''
    const nextShelf = typeof shelf === 'string' ? shelf : ''
    const nextShelfNumber = typeof shelfNumber === 'string' ? shelfNumber : ''
    if (!nextCall && !nextShelf) return
    if (
      nextCall === (result.value?.call_no || '') &&
      nextShelf === holdingInput.value &&
      nextShelfNumber === activeShelfNumber.value
    ) {
      return
    }
    callNoInput.value = nextCall
    holdingInput.value = nextShelf
    locate(nextCall, nextShelf, nextShelfNumber)
  },
)
</script>

<template>
  <div class="layout-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">特色服务 · 馆藏布局</p>
        <h1>馆藏布局</h1>
        <p class="page-subtitle">查看四层馆藏分区、开敞区与索书号定位</p>
      </div>
      <button class="btn btn-secondary btn-sm" type="button" @click="resetView">重置视角</button>
    </header>

    <div v-if="loading" class="status-msg" role="status">正在加载布局…</div>
    <div v-else-if="error && !layout" class="status-msg error" role="alert">
      {{ error }}
      <button class="btn btn-secondary btn-sm" type="button" @click="loadLayoutData">重新加载</button>
    </div>

    <div v-else class="layout-body">
      <div class="layout-main">
        <section class="map-panel">
          <div class="map-toolbar">
            <!-- 楼层切换是「按钮组单选」，不是 ARIA tabs（无 tabpanel、无方向键） -->
            <div class="floor-tabs" role="group" aria-label="楼层">
              <button
                v-for="floor in floors"
                :key="floor.level"
                type="button"
                :aria-pressed="mode === 'floor' && activeLevel === floor.level"
                :class="{ active: mode === 'floor' && activeLevel === floor.level }"
                @click="switchFloor(floor.level)"
              >
                {{ floor.level }}F
              </button>
              <button
                type="button"
                :aria-pressed="mode === 'building'"
                :class="{ active: mode === 'building' }"
                @click="mode = 'building'"
              >
                整馆
              </button>
            </div>

            <form class="callno-form" @submit.prevent="locate(callNoInput, holdingInput)">
              <label class="callno-field">
                <AppIcon name="search" :size="15" />
                <input
                  v-model="callNoInput"
                  type="text"
                  placeholder="索书号"
                  aria-label="索书号"
                  spellcheck="false"
                />
              </label>
              <label class="callno-field callno-field--holding">
                <input
                  v-model="holdingInput"
                  type="text"
                  placeholder="馆藏地"
                  aria-label="馆藏地"
                  spellcheck="false"
                />
              </label>
              <button class="callno-submit btn btn-primary" type="submit" :disabled="locating">
                {{ locating ? '定位中…' : '定位' }}
              </button>
            </form>
          </div>

          <div class="map-stage">
            <LayoutScene
              :floors="floors"
              :active-level="activeLevel"
              :mode="mode"
              :highlight="highlight"
              :zone-counts="zoneCounts"
              :view-angle="viewAngle"
              :reset-signal="resetSignal"
              @select-feature="onSelectFeature"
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
        </section>

        <aside class="map-side">
          <div v-if="error" class="result-card miss" role="alert">
            <p class="result-callno">{{ callNoInput || holdingInput }}</p>
            <p class="result-note">{{ error }}</p>
          </div>

          <div v-else-if="result" class="result-card" :class="{ miss: !result.matched }" aria-live="polite">
            <template v-if="result.matched">
              <p class="result-callno">{{ result.call_no || '馆藏地定位' }}</p>
              <p class="result-where">
                <strong>{{ result.floor_name || `${result.floor}楼` }}</strong>
                <template v-if="resultTitle">
                  <span class="result-dot">·</span>
                  <span>{{ resultTitle }}</span>
                </template>
              </p>
              <p class="result-status">
                <span class="status-pill" :class="`tone-${statusTone}`">{{ result.status_label }}</span>
                <span
                  v-if="resultAnchorCount === 0 && result.status === 'legacy_class_fallback'"
                  class="status-pill tone-partial"
                >
                  仅楼层
                </span>
                <span class="result-source">{{ sourceLabel }}</span>
              </p>
              <p v-if="result.rack_label" class="result-shelf">
                <span class="shelf-tag">目录架号 {{ result.rack_label }}</span>
              </p>
              <p v-if="resultAnchorCount === 1" class="result-note">
                {{ result.anchors[0].label }}
              </p>
              <details v-else-if="resultAnchorCount > 1" class="result-details">
                <summary>查看命中的书架段</summary>
                <ul class="segment-list">
                  <li v-for="anchor in result.anchors" :key="anchor.feature_id">{{ anchor.label }}</li>
                </ul>
              </details>
            </template>
            <template v-else>
              <p class="result-callno">{{ result.call_no || '未输入索书号' }}</p>
              <p class="result-note">{{ result.message || '无法确定这个馆藏位置。' }}</p>
            </template>
          </div>

          <div v-else-if="selectedFeature" class="result-card">
            <p class="result-callno">
              {{ activeFloor?.name }} ·
              {{ featureTypeLabel(selectedFeature.type) }}
            </p>
            <p class="result-where">
              <strong>{{ selectedFeature.label }}</strong>
            </p>
            <p v-if="selectedZone" class="result-note">
              {{ selectedZone.short_label || selectedZone.label }}
              <template v-if="selectedZone.subject && selectedZone.subject !== '用户新增分组'">
                · {{ selectedZone.subject }}
              </template>
            </p>
            <p v-if="selectedFeature.rack_group" class="result-note">
              原图分组：{{ selectedFeature.rack_group }}
            </p>
            <p v-if="selectedCountMeaningful" class="result-note">
              该分区在馆约 {{ formatCount(selectedCount) }}。
            </p>
          </div>

          <div v-else-if="selectedZone" class="result-card">
            <p class="result-callno">{{ activeFloor?.name }}</p>
            <p class="result-where">
              <strong>{{ selectedZone.label }}</strong>
            </p>
            <p v-if="selectedZone.subject && selectedZone.subject !== '用户新增分组'" class="result-note">
              {{ selectedZone.subject }}
            </p>
            <p class="result-facts">
              <span v-if="selectedZone.class_codes?.length">
                分类 {{ selectedZone.class_codes.join('/') }}
              </span>
              <span v-if="shelfRange(selectedZone)">书架号 {{ shelfRange(selectedZone) }}</span>
              <span v-if="selectedCountMeaningful">在馆约 {{ formatCount(selectedCount) }}</span>
            </p>
            <details v-if="selectedZoneFeatures.length" class="result-details">
              <summary>{{ selectedZoneFeatures.length }} 个书架段或图元</summary>
              <ul class="segment-list">
                <li v-for="feature in selectedZoneFeatures" :key="feature.id">{{ feature.label }}</li>
              </ul>
            </details>
          </div>

          <div class="legend-card">
            <p class="legend-title">
              {{ mode === 'building' ? '全馆分区' : `${activeFloor?.name || ''}分区` }}
            </p>
            <ul class="legend-list">
              <li
                v-for="zone in mode === 'building' ? allZones : floorZones"
                :key="`${zone.floor || activeLevel}:${zone.id}`"
              >
                <button
                  type="button"
                  class="legend-row"
                  :class="{ active: selectedZone?.id === zone.id }"
                  @click="pickZone(zone)"
                >
                  <span class="legend-swatch" :style="{ background: zone.color }"></span>
                  <span class="legend-code" :title="zone.class_codes?.join('/') || ''">
                    {{ zoneCode(zone) }}
                  </span>
                  <span class="legend-label">{{ zone.short_label || zone.label }}</span>
                  <span class="legend-range">{{
                    zoneMeta(zone, mode === 'building' ? zone.floor : null)
                  }}</span>
                </button>
              </li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  </div>
</template>

<style scoped>
.layout-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.layout-body {
  display: block;
}

.layout-main {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: var(--space-4);
  align-items: start;
}

.map-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.map-stage {
  position: relative;
  height: clamp(420px, 58vh, 660px);
}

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

/** 索书号与馆藏地是两个独立字段；馆藏地来自书目详情时可直接带入 */
.callno-form {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1 1 360px;
}

.callno-field {
  display: flex;
  flex: 1 1 140px;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  height: 40px;
  padding: 0 11px;
  border: 1px solid var(--color-border-input);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.callno-field:focus-within {
  border-color: var(--color-primary);
}

.callno-field input {
  width: 100%;
  min-width: 0;
  flex: 1 1 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
}

.callno-field--holding input {
  font-family: var(--font-sans);
}

.callno-submit {
  flex-shrink: 0;
  height: 40px;
  padding: 0 18px;
  border-radius: var(--radius-full);
  font-size: var(--text-sm);
  white-space: nowrap;
}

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
  line-height: var(--leading-normal);
}

.result-where strong {
  font-weight: var(--weight-semibold);
}

.result-dot {
  color: var(--color-text-muted);
}

.result-status {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
}

.status-pill {
  display: inline-block;
  padding: 3px 9px;
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
}

.status-pill.tone-good {
  background: var(--color-success-bg);
  color: var(--color-success-text);
}

.status-pill.tone-partial {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.status-pill.tone-caution {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.status-pill.tone-attention {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.status-pill.tone-muted {
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
}

.result-shelf {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-2);
}

.shelf-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  font-variant-numeric: tabular-nums;
}

.result-source {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.result-facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: var(--space-2) 0;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.result-facts span {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
}

.result-note {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-loose);
}

.result-details {
  margin-top: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.result-details summary {
  cursor: pointer;
  color: var(--color-primary-text);
}

.segment-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
  color: var(--color-text-muted);
  line-height: var(--leading-loose);
}

.segment-list li::before {
  content: '·';
  margin-right: 6px;
  color: var(--color-text-muted);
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

.legend-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 460px;
  overflow-y: auto;
}

.legend-row {
  display: grid;
  grid-template-columns: 10px 54px minmax(0, 1fr) auto;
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
  overflow: hidden;
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.legend-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.legend-range {
  color: var(--color-text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

@media (max-width: 1023px) {
  .layout-main {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .map-toolbar {
    flex-direction: column;
    align-items: stretch;
  }

  .callno-form {
    flex-wrap: wrap;
    width: 100%;
    flex-basis: auto;
  }

  .callno-field {
    flex: 1 1 100%;
  }

  .callno-submit {
    width: 100%;
  }

  .floor-tabs {
    justify-content: space-between;
  }
}
</style>
