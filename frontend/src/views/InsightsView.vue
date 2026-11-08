<script setup>
/**
 * 馆藏分析（Tier 2.7）。
 *
 * 赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点」。
 * 本页做数据侧盘点：采购缺口、长期闲置、编目重复，以及开放数据导入提供的
 * 结构性缺口与热门借阅。页面只读快照，重新分析必须由按钮显式触发。
 *
 * 归属边界：purchase / idle / duplicate 归本系统的馆藏分析；
 * category_gap / borrowed_hot 归开放数据导入。页面只读后两者，重算按钮对它们禁用。
 */
import { computed, onMounted, ref } from 'vue'
import * as api from '../api/insights'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import AppIcon from '../components/common/AppIcon.vue'
import { categoryLabel } from '../utils/displayLabels'
import { barPercent, formatDateTime, formatNumber } from '../utils/format'

const report = ref(null)
const overview = ref(null)
const thresholds = ref(null)
const overviewUnavailable = ref(false)
const activeKind = ref('')
const showAllHot = ref(false)

const kindDefinitions = computed(() => [...(report.value?.kinds || [])].sort((a, b) => a.order - b.order))
const kindMeta = computed(() => {
  const map = {}
  for (const kind of kindDefinitions.value) map[kind.key] = kind
  return map
})
const kindTabs = computed(() => [
  { key: '', label: '全部' },
  ...kindDefinitions.value.map((kind) => ({
    key: kind.key,
    label: kind.label,
    hint: kind.hint,
  })),
])
const activeMeta = computed(() => kindMeta.value[activeKind.value] || null)
const ownedLabels = computed(() =>
  kindDefinitions.value.filter((kind) => kind.source === 'owned').map((kind) => kind.label),
)

const { loading, error, run } = useAsyncGuard('分析失败')

const canRecompute = computed(() => !activeMeta.value || activeMeta.value.source === 'owned')
const recomputeHint = computed(
  () => activeMeta.value?.recompute_hint || `重新计算${ownedLabels.value.join('、')}`,
)

function kindText(key, field) {
  return kindMeta.value[key]?.[field] || ''
}

async function fetchCore() {
  // 阈值只是解释报告的辅助数据；它挂了不能让主报告一起失败，
  // 否则管理员会看到“分析失败”并误触发一次昂贵的全量重算。
  const [reportResult, thresholdResult] = await Promise.allSettled([
    api.getCollectionReport(),
    api.getThresholds(),
  ])
  if (reportResult.status === 'rejected') throw reportResult.reason
  const reportData = reportResult.value
  const thresholdData = thresholdResult.status === 'fulfilled' ? thresholdResult.value : null

  let overviewData = null
  overviewUnavailable.value = false
  try {
    overviewData = await api.getCollectionOverview()
  } catch {
    // 概览只补充总量与流通规模；端点不可用时其余分析仍应可读，页面会标明缺少哪部分。
    overviewUnavailable.value = true
  }
  return { reportData, thresholdData, overviewData }
}

function applyData(data) {
  report.value = data.reportData
  thresholds.value = data.thresholdData
  overview.value = data.overviewData
}

async function load() {
  const data = await run(fetchCore, { latest: true })
  if (data) applyData(data)
}

async function recompute() {
  if (!canRecompute.value) return
  const data = await run(
    async () => {
      await api.refreshCollection(activeKind.value)
      return fetchCore()
    },
    { latest: true },
  )
  if (data) applyData(data)
}

const byKind = computed(() => {
  const map = {}
  for (const item of report.value?.items || []) {
    if (!map[item.kind]) map[item.kind] = []
    map[item.kind].push(item)
  }
  return map
})

const gapItems = computed(() => byKind.value.category_gap || [])
const purchaseItems = computed(() => byKind.value.purchase || [])
const idleItem = computed(() => (byKind.value.idle || [])[0] || null)
const duplicateItem = computed(() => (byKind.value.duplicate || [])[0] || null)
const hotItem = computed(() => (byKind.value.borrowed_hot || [])[0] || null)

const idleEvidence = computed(() => idleItem.value?.evidence || {})
const idleTotal = computed(() => Number(idleEvidence.value.total) || 0)
const idleNever = computed(() => Number(idleEvidence.value.never_borrowed) || 0)
const idleStale = computed(() => Number(idleEvidence.value.stale) || 0)
const idleSample = computed(() => idleEvidence.value.sample || [])

const duplicateCount = computed(() => Number(duplicateItem.value?.evidence?.count) || 0)
const duplicateSample = computed(() => duplicateItem.value?.evidence?.sample || [])
const duplicateMax = computed(() => Math.max(1, ...duplicateSample.value.map((x) => x.copies || 0)))

const hotTitles = computed(() => hotItem.value?.evidence?.titles || [])
const hotMax = computed(() => Math.max(1, ...hotTitles.value.map((x) => x.borrows || 0)))
const visibleHotTitles = computed(() => (showAllHot.value ? hotTitles.value : hotTitles.value.slice(0, 10)))

const gapScale = computed(() =>
  Math.max(
    0.01,
    ...gapItems.value.flatMap((item) => [
      item.evidence?.demand_share || 0,
      item.evidence?.holding_share || 0,
    ]),
  ),
)
const purchaseMax = computed(() =>
  Math.max(1, ...purchaseItems.value.map((item) => item.evidence?.recent_borrows || 0)),
)

const summaryStats = computed(() => {
  if (!report.value) return []
  if (overview.value) {
    return [
      { label: '馆藏总量', value: formatNumber(overview.value.total_books) },
      {
        label: `近 ${overview.value.window_days} 天有借阅`,
        value: formatNumber(overview.value.active_books),
      },
      { label: kindText('idle', 'label'), value: formatNumber(idleTotal.value) },
      { label: kindText('duplicate', 'label'), value: formatNumber(duplicateCount.value) },
    ]
  }
  return [
    { label: kindText('purchase', 'label'), value: formatNumber(purchaseItems.value.length) },
    { label: kindText('category_gap', 'label'), value: formatNumber(gapItems.value.length) },
    { label: kindText('idle', 'label'), value: formatNumber(idleTotal.value) },
    { label: kindText('duplicate', 'label'), value: formatNumber(duplicateCount.value) },
  ]
})

function plainText(value) {
  return String(value || '').replace(/。\s*$/, '')
}

function percent(value) {
  const n = Number(value)
  return Number.isFinite(n) ? `${(n * 100).toFixed(1)}%` : '—'
}

function categoryName(value) {
  return categoryLabel(value) || '未分类'
}

function cardVisible(kind) {
  return !activeKind.value || activeKind.value === kind
}

function shareWidth(value) {
  return barPercent(value, gapScale.value)
}

function purchaseWidth(value) {
  return barPercent(value, purchaseMax.value)
}

function duplicateWidth(value) {
  return barPercent(value, duplicateMax.value)
}

function hotWidth(value) {
  return barPercent(value, hotMax.value)
}

function idleWidth(value) {
  const total = Math.max(idleTotal.value, 1)
  return `${Math.min(100, Math.max(0, ((Number(value) || 0) / total) * 100))}%`
}

onMounted(load)
</script>

<template>
  <div class="insights-view">
    <header class="page-head">
      <div class="head-copy">
        <p class="eyebrow">馆藏数据 · 运营分析</p>
        <h1>馆藏分析</h1>
        <p class="page-subtitle">汇集采购、闲置、编目与借阅数据</p>
      </div>
      <button
        class="btn"
        type="button"
        :disabled="loading || !canRecompute"
        :title="recomputeHint"
        @click="recompute"
      >
        <AppIcon name="refresh-cw" :size="15" />
        {{ loading ? '分析中…' : '重新分析' }}
      </button>
    </header>

    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
      <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
    </div>

    <div v-if="loading && !report" class="state-card" role="status">
      <AppIcon name="loader" :size="18" />
      <span>正在读取分析快照…</span>
    </div>

    <template v-else-if="report">
      <section class="stat-strip" aria-label="馆藏概览">
        <div v-for="stat in summaryStats" :key="stat.label" class="item">
          <span class="value">{{ stat.value }}</span>
          <span class="label">{{ stat.label }}</span>
        </div>
      </section>
      <p v-if="report.generated_at" class="method-meta">
        快照生成于 {{ formatDateTime(report.generated_at) }}
      </p>
      <p v-if="overviewUnavailable" class="overview-note">
        <AppIcon name="info" :size="13" />
        总量与流通统计暂不可用，以下分析仍基于当前快照。
      </p>

      <div class="list-toolbar">
        <div class="segmented" role="group" aria-label="分析类别">
          <button
            v-for="tab in kindTabs"
            :key="tab.key"
            type="button"
            :class="{ active: activeKind === tab.key }"
            :aria-pressed="activeKind === tab.key"
            :title="tab.hint || '显示全部类别'"
            @click="activeKind = tab.key"
          >
            {{ tab.label }}
          </button>
        </div>
        <p v-if="!canRecompute" class="filter-hint">
          <AppIcon name="info" :size="13" />
          {{ activeMeta?.recompute_hint }}
        </p>
      </div>

      <div class="insight-grid" :class="{ filtered: activeKind }">
        <!-- 结构性缺口 -->
        <section v-if="cardVisible('category_gap')" class="analysis-card card-gap">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="bar-chart" :size="16" />
              </span>
              <h2>{{ kindText('category_gap', 'label') }}</h2>
              <span class="count">{{ gapItems.length }} 类</span>
            </div>
            <span class="source-pill">{{ kindText('category_gap', 'source_label') }}</span>
          </header>
          <p class="card-desc">{{ kindText('category_gap', 'description') }}</p>

          <div v-if="gapItems.length" class="gap-list">
            <article v-for="item in gapItems" :key="item.evidence.class" class="gap-row">
              <div class="gap-top">
                <strong>{{ item.evidence.class }}</strong>
                <span class="ratio" :class="`ratio-${item.severity}`">
                  {{ Number(item.evidence.ratio || 0).toFixed(2) }}×
                </span>
              </div>
              <div class="bar-line">
                <span class="bar-label">借阅</span>
                <span class="bar-track">
                  <span
                    class="bar-fill demand"
                    :style="{ width: shareWidth(item.evidence.demand_share) }"
                  ></span>
                </span>
                <span class="bar-value">
                  {{ percent(item.evidence.demand_share) }} · {{ formatNumber(item.evidence.demand_rows) }} 次
                </span>
              </div>
              <div class="bar-line">
                <span class="bar-label">馆藏</span>
                <span class="bar-track">
                  <span
                    class="bar-fill holdings"
                    :style="{ width: shareWidth(item.evidence.holding_share) }"
                  ></span>
                </span>
                <span class="bar-value">
                  {{ percent(item.evidence.holding_share) }} · {{ formatNumber(item.evidence.holdings) }} 册
                </span>
              </div>
            </article>
          </div>
          <p v-else class="empty-note">{{ kindText('category_gap', 'empty_text') }}</p>
          <p v-if="gapItems.length" class="caveat">{{ gapItems[0].evidence.caveat }}</p>
        </section>

        <!-- 闲置盘点 -->
        <section v-if="cardVisible('idle')" class="analysis-card card-idle">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="clock" :size="16" />
              </span>
              <h2>{{ kindText('idle', 'label') }}</h2>
              <span class="count">{{ formatNumber(idleTotal) }} 册</span>
            </div>
            <span class="source-pill">{{ kindText('idle', 'source_label') }}</span>
          </header>

          <template v-if="idleItem">
            <p class="insight-title">{{ idleItem.title }}</p>
            <p class="card-desc">{{ plainText(idleItem.detail) }}</p>
            <div class="idle-bar" aria-hidden="true">
              <span class="idle-seg never" :style="{ width: idleWidth(idleNever) }"></span>
              <span class="idle-seg stale" :style="{ width: idleWidth(idleStale) }"></span>
            </div>
            <div class="idle-legend">
              <span>
                <i class="dot never"></i>从未借阅 <b>{{ formatNumber(idleNever) }}</b> 册（{{
                  percent(idleNever / Math.max(idleTotal, 1))
                }}）
              </span>
              <span>
                <i class="dot stale"></i>超过一年未借 <b>{{ formatNumber(idleStale) }}</b> 册（{{
                  percent(idleStale / Math.max(idleTotal, 1))
                }}）
              </span>
            </div>
            <ul v-if="idleSample.length" class="sample-list">
              <li v-for="book in idleSample.slice(0, 6)" :key="book.book_id">
                <span class="sample-title" :title="book.title">{{ book.title }}</span>
                <span class="sample-cat">{{ categoryName(book.category) }}</span>
              </li>
            </ul>
          </template>
          <p v-else class="empty-note">{{ kindText('idle', 'empty_text') }}</p>
        </section>

        <!-- 采购建议 -->
        <section v-if="cardVisible('purchase')" class="analysis-card card-purchase">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="book-open" :size="16" />
              </span>
              <h2>{{ kindText('purchase', 'label') }}</h2>
              <span class="count">{{ purchaseItems.length }} 本</span>
            </div>
            <span class="source-pill">{{ kindText('purchase', 'source_label') }}</span>
          </header>
          <p class="card-desc">{{ kindText('purchase', 'description') }}</p>

          <ol v-if="purchaseItems.length" class="rank-list">
            <li v-for="(item, i) in purchaseItems" :key="item.evidence.book_id" class="rank-item">
              <span class="rank-no">{{ i + 1 }}</span>
              <div class="rank-main">
                <div class="rank-title">
                  <span :title="item.evidence.title">{{ item.evidence.title }}</span>
                  <span class="copies">{{ item.evidence.copies }} 册</span>
                </div>
                <div class="rank-meta">
                  <span>{{ item.evidence.author || '作者未标注' }}</span>
                  <span>{{ categoryName(item.evidence.category) }}</span>
                </div>
                <div class="bar-line">
                  <span class="bar-track">
                    <span
                      class="bar-fill demand"
                      :style="{ width: purchaseWidth(item.evidence.recent_borrows) }"
                    ></span>
                  </span>
                  <span class="bar-value">{{ item.evidence.recent_borrows }} 次</span>
                </div>
              </div>
            </li>
          </ol>
          <p v-else class="empty-note">{{ kindText('purchase', 'empty_text') }}</p>
        </section>

        <!-- 编目重复 -->
        <section v-if="cardVisible('duplicate')" class="analysis-card card-duplicate">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="file-text" :size="16" />
              </span>
              <h2>{{ kindText('duplicate', 'label') }}</h2>
              <span class="count">{{ formatNumber(duplicateCount) }} 组</span>
            </div>
            <span class="source-pill">{{ kindText('duplicate', 'source_label') }}</span>
          </header>

          <template v-if="duplicateItem">
            <p class="insight-title">{{ duplicateItem.title }}</p>
            <p class="card-desc">{{ plainText(duplicateItem.detail) }}</p>
            <ol class="rank-list compact">
              <li v-for="(sample, i) in duplicateSample" :key="sample.title" class="rank-item">
                <span class="rank-no">{{ i + 1 }}</span>
                <div class="rank-main">
                  <div class="rank-title">
                    <span :title="sample.title">{{ sample.title }}</span>
                    <span class="copies">{{ sample.copies }} 条</span>
                  </div>
                  <div class="bar-line">
                    <span class="bar-track">
                      <span
                        class="bar-fill duplicate"
                        :style="{ width: duplicateWidth(sample.copies) }"
                      ></span>
                    </span>
                  </div>
                </div>
              </li>
            </ol>
          </template>
          <p v-else class="empty-note">{{ kindText('duplicate', 'empty_text') }}</p>
        </section>

        <!-- 热门借阅 -->
        <section v-if="cardVisible('borrowed_hot')" class="analysis-card card-hot">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="bar-chart" :size="16" />
              </span>
              <h2>{{ kindText('borrowed_hot', 'label') }}</h2>
              <span class="count">{{ hotTitles.length }} 题名</span>
            </div>
            <span class="source-pill">{{ kindText('borrowed_hot', 'source_label') }}</span>
          </header>

          <template v-if="hotTitles.length">
            <p class="card-desc">
              {{ plainText(hotItem?.detail || kindText('borrowed_hot', 'description')) }}
            </p>
            <ol class="rank-list">
              <li v-for="(title, i) in visibleHotTitles" :key="title.title" class="rank-item">
                <span class="rank-no">{{ i + 1 }}</span>
                <div class="rank-main">
                  <div class="rank-title">
                    <span :title="title.title">{{ title.title }}</span>
                    <span class="copies">{{ formatNumber(title.borrows) }} 次</span>
                  </div>
                  <div class="bar-line">
                    <span class="bar-track">
                      <span class="bar-fill hot" :style="{ width: hotWidth(title.borrows) }"></span>
                    </span>
                  </div>
                </div>
              </li>
            </ol>
            <button
              v-if="hotTitles.length > 10"
              class="link-btn"
              type="button"
              @click="showAllHot = !showAllHot"
            >
              {{ showAllHot ? '收起' : `展开全部 ${hotTitles.length} 条` }}
            </button>
            <p v-if="hotItem?.evidence?.caveat" class="caveat">{{ hotItem.evidence.caveat }}</p>
          </template>
          <p v-else class="empty-note">{{ kindText('borrowed_hot', 'empty_text') }}</p>
        </section>

        <!-- 阈值与口径 -->
        <section class="analysis-card card-method">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="info" :size="16" />
              </span>
              <h2>判定阈值与数据说明</h2>
            </div>
          </header>

          <dl v-if="thresholds?.fields?.length" class="threshold-grid">
            <div v-for="field in thresholds.fields" :key="field.key">
              <dt>{{ field.label }}</dt>
              <dd>{{ field.value }}</dd>
            </div>
          </dl>
          <p v-if="thresholds" class="method-note">{{ thresholds.note }}</p>
          <p class="method-note">{{ report.ownership_note }}</p>
          <p class="method-note">{{ report.limitation_note }}</p>
          <p v-if="overview" class="method-meta">
            馆藏分类 {{ overview.categories }} 类 · 窗口内借阅 {{ formatNumber(overview.borrow_records) }} 次
          </p>
        </section>
      </div>
    </template>

    <div v-else-if="!error" class="empty-state">
      <AppIcon name="info" :size="36" />
      <p>暂无分析快照，请点击「重新分析」生成</p>
    </div>
  </div>
</template>

<style scoped>
.insights-view {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* 页头 */
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-copy {
  min-width: 0;
}

.overview-note {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: calc(-1 * var(--space-3)) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.filter-hint {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 0 0 0 auto;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.insights-view .segmented {
  flex-wrap: nowrap;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}

.insights-view .segmented::-webkit-scrollbar {
  display: none;
}

/* 分析卡片布局 */
.insight-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(300px, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.card-gap {
  grid-column: 1;
  grid-row: 1;
}

.card-idle {
  grid-column: 2;
  grid-row: 1;
}

.card-purchase {
  grid-column: 1;
  grid-row: 2;
}

.card-duplicate {
  grid-column: 2;
  grid-row: 2;
}

.card-hot {
  grid-column: 1;
  grid-row: 3;
}

.card-method {
  grid-column: 2;
  grid-row: 3;
}

.insight-grid.filtered .analysis-card {
  grid-column: 1 / -1;
  grid-row: auto;
}

.analysis-card {
  min-width: 0;
  padding: var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

.card-title h2 {
  margin: 0;
  font-size: var(--text-base);
}

.card-icon {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

.count,
.source-pill {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}

.card-desc {
  margin: 0 0 var(--space-3);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

/* 供需缺口 */
.gap-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.gap-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.gap-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.gap-top strong {
  font-size: var(--text-sm);
}

.ratio {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  font-variant-numeric: tabular-nums;
}

.ratio-high {
  color: var(--color-error-text);
  background: var(--color-error-bg);
}

.ratio-medium {
  color: var(--color-warning-text);
  background: var(--color-warning-bg);
}

.ratio-info {
  color: var(--color-text-muted);
  background: var(--color-surface);
}

/* 通用条形 */
.bar-line {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.bar-label {
  flex: 0 0 28px;
}

.bar-track {
  flex: 1;
  min-width: 0;
  height: 6px;
  overflow: hidden;
  border-radius: var(--radius-full);
  background: var(--color-surface);
}

.bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--color-primary-strong);
}

.bar-fill.holdings {
  background: var(--color-text-muted);
  opacity: 0.45;
}

.bar-fill.duplicate {
  background: var(--color-warning);
}

.bar-value {
  flex: 0 0 auto;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

/* 闲置构成 */
.idle-bar {
  display: flex;
  height: 12px;
  margin-bottom: var(--space-3);
  overflow: hidden;
  border-radius: var(--radius-full);
  background: var(--color-surface);
}

.idle-seg {
  display: block;
  height: 100%;
}

.idle-seg.never {
  background: var(--color-text-muted);
  opacity: 0.35;
}

.idle-seg.stale {
  background: var(--color-warning);
}

.idle-legend {
  display: flex;
  flex-direction: column;
  gap: 5px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.idle-legend b {
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}

.dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-right: 6px;
  border-radius: var(--radius-full);
}

.dot.never {
  background: var(--color-text-muted);
  opacity: 0.35;
}

.dot.stale {
  background: var(--color-warning);
}

.insight-title {
  margin: 0 0 6px;
  font-weight: var(--weight-semibold);
  line-height: var(--leading-normal);
}

.sample-list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: var(--space-3) 0 0;
  padding: 0;
}

.sample-list li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
}

.sample-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--color-text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sample-cat {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

/* 排名列表 */
.rank-list {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
}

.rank-list.compact {
  gap: var(--space-2);
}

.rank-item {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}

.rank-no {
  flex: 0 0 20px;
  padding-top: 1px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.rank-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.rank-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.rank-title > span:first-child {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--color-text);
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.copies {
  flex-shrink: 0;
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.rank-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.link-btn {
  margin-top: var(--space-3);
  padding: 0;
  border: 0;
  background: none;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
}

.link-btn:hover {
  text-decoration: underline;
}

/* 阈值与口径 */
.threshold-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2) var(--space-3);
  margin: 0 0 var(--space-3);
}

.threshold-grid dt {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.threshold-grid dd {
  margin: 2px 0 0;
  font-size: var(--text-sm);
}

.method-note {
  margin: 0 0 var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.method-note:last-child {
  margin-bottom: 0;
}

.method-meta {
  margin: var(--space-2) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.caveat,
.empty-note {
  margin: var(--space-3) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.empty-note {
  padding: var(--space-6) 0;
  text-align: center;
}

.state-card {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  min-height: 220px;
  padding: var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

@media (max-width: 900px) {
  .insight-grid {
    grid-template-columns: 1fr;
  }

  .card-gap,
  .card-idle,
  .card-purchase,
  .card-duplicate,
  .card-hot,
  .card-method {
    grid-column: 1;
    grid-row: auto;
  }

  .filter-hint {
    margin-left: 0;
  }
}

@media (max-width: 640px) {
  .page-head {
    align-items: flex-start;
  }

  .page-head .btn {
    width: 100%;
  }

  .analysis-card {
    padding: var(--space-4);
  }

  .threshold-grid {
    grid-template-columns: 1fr;
  }
}
</style>
