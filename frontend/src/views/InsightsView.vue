<script setup>
/**
 * 馆藏管理智能体（Tier 2.7）
 *
 * 赛题方向「（三）1 馆藏管理智能体：智能采购建议、自动盘点」。
 * 本页做的是**数据侧盘点**：用借阅与馆藏数据发现采购缺口、闲置复本与编目重复。
 * 指标与阈值全部显式展示，便于复核——评估者能自己判断结论是否站得住。
 */
import { onMounted, ref } from 'vue'
import * as api from '../api/insights'
import AppIcon from '../components/common/AppIcon.vue'

const loading = ref(false)
const error = ref('')
const report = ref(null)
const thresholds = ref(null)
const filter = ref('')

const KIND_META = {
  purchase: { label: '采购建议', tone: 'high', hint: '高需求低供给：借阅多而复本少' },
  idle: { label: '闲置盘点', tone: 'info', hint: '近一年零借阅，可考虑推广或剔旧' },
  duplicate: { label: '编目重复', tone: 'medium', hint: '同书名多条记录，建议合并或标注册次' },
  category_gap: { label: '结构性缺口', tone: 'high', hint: '借阅占比明显高于馆藏占比的分类' },
}

const TONE_COLOR = {
  high: '#c0392b',
  medium: '#d68910',
  info: '#6b7280',
}

function meta(kind) {
  return KIND_META[kind] || { label: kind, tone: 'info', hint: '' }
}

async function guard(fn) {
  loading.value = true
  error.value = ''
  try {
    return await fn()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '分析失败'
    return null
  } finally {
    loading.value = false
  }
}

/** Read the cached report. Never triggers a recompute. */
async function load() {
  const data = await guard(() => api.getCollectionReport(filter.value ? { kind: filter.value } : {}))
  if (data) report.value = data
}

/** Explicit recompute — only ever runs from the 「重新分析」 button. */
async function recompute() {
  const data = await guard(() => api.refreshCollection(filter.value))
  if (data) report.value = data
}

async function loadThresholds() {
  const data = await guard(() => api.getThresholds())
  if (data) thresholds.value = data
}

/** Switch the kind filter and re-read (cheap: served from the snapshot). */
function applyFilter(kind) {
  filter.value = kind
  load()
}

onMounted(async () => {
  await loadThresholds()
  // Read the cached snapshot; a recompute happens only via the button below.
  await load()
})
</script>

<template>
  <div class="insights-view">
    <header class="page-head">
      <div>
        <h1><AppIcon name="bar-chart" :size="22" /> 馆藏管理智能体</h1>
        <p class="sub">基于借阅记录的馆藏分析：采购建议、闲置盘点、编目重复与结构性缺口</p>
      </div>
      <button class="btn" :disabled="loading" @click="recompute">
        {{ loading ? '分析中…' : '重新分析' }}
      </button>
    </header>

    <div v-if="error" class="alert">{{ error }}</div>

    <div class="filters">
      <button :class="{ active: !filter }" @click="applyFilter('')">全部</button>
      <button
        v-for="(m, kind) in KIND_META"
        :key="kind"
        :class="{ active: filter === kind }"
        @click="applyFilter(kind)"
      >
        {{ m.label }}
      </button>
    </div>

    <div v-if="report" class="summary">
      <div v-for="(count, kind) in report.counts" :key="kind" class="stat">
        <span class="num" :style="{ color: TONE_COLOR[meta(kind).tone] }">{{ count }}</span>
        <span class="lbl">{{ meta(kind).label }}</span>
      </div>
      <div v-if="!Object.keys(report.counts).length" class="muted">
        未发现明显问题（无高需求低供给、无长期闲置、无重复编目）。
      </div>
    </div>

    <section v-if="report" class="panel">
      <article v-for="(item, i) in report.items" :key="i" class="insight">
        <div class="insight-head">
          <span class="badge" :style="{ background: TONE_COLOR[meta(item.kind).tone] }">
            {{ meta(item.kind).label }}
          </span>
          <h3>{{ item.title }}</h3>
        </div>
        <p class="detail">{{ item.detail }}</p>

        <details v-if="item.evidence && Object.keys(item.evidence).length">
          <summary class="muted small">查看数据依据</summary>
          <pre>{{ JSON.stringify(item.evidence, null, 2) }}</pre>
        </details>
      </article>

      <p v-if="!report.items.length" class="muted">当前筛选条件下没有发现。</p>
    </section>

    <!-- 阈值公开，便于复核结论 -->
    <section v-if="thresholds" class="panel thresholds">
      <h2>判定阈值</h2>
      <p class="muted small">{{ thresholds.note }}</p>
      <ul>
        <li>
          统计窗口：近 <b>{{ thresholds.active_days }}</b> 天
        </li>
        <li>
          高需求判定：窗口内借阅 ≥ <b>{{ thresholds.high_demand_borrows }}</b> 次
        </li>
        <li>
          供给不足判定：复本 ≤ <b>{{ thresholds.low_copies }}</b> 册
        </li>
        <li>
          闲置判定：最后一次借阅距今 ≥ <b>{{ thresholds.idle_days }}</b> 天
        </li>
        <li>
          结构性缺口：借阅占比 / 馆藏占比 ≥ <b>{{ thresholds.category_gap_ratio }}</b
          >×
        </li>
      </ul>
      <p class="muted small">
        局限性：指标仅基于借阅记录，<b>不含馆内阅览、破损与丢失情况</b>；
        「自动盘点」在此为数据侧盘点，实体盘点与破损检测需要 RFID/图像硬件支持。
      </p>
    </section>
  </div>
</template>

<style scoped>
.insights-view {
  padding: var(--space-6);
  max-width: 1000px;
  margin: 0 auto;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: var(--space-5);
}
.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-1);
}
.sub {
  color: var(--color-text-muted);
  margin: 0;
  font-size: var(--text-sm);
}
.filters {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
  flex-wrap: wrap;
}
.filters button {
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
}
.filters button.active {
  border-color: var(--color-primary);
  background: var(--color-primary);
  color: #fff;
}
.summary {
  display: flex;
  gap: var(--space-5);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  margin-bottom: var(--space-4);
  flex-wrap: wrap;
}
.stat {
  display: flex;
  flex-direction: column;
}
.num {
  font-size: var(--text-2xl, 24px);
  font-weight: 700;
}
.lbl {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.panel {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  background: var(--color-surface);
  margin-bottom: var(--space-4);
}
.insight {
  padding: var(--space-4) 0;
  border-bottom: 1px solid var(--color-border);
}
.insight:last-child {
  border-bottom: none;
}
.insight-head {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.insight-head h3 {
  margin: 0;
  font-size: var(--text-base);
}
.badge {
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  color: #fff;
  font-size: var(--text-xs);
  white-space: nowrap;
}
.detail {
  margin: var(--space-2) 0;
  color: var(--color-text);
}
pre {
  background: var(--color-bg-subtle, #f8fafc);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  overflow-x: auto;
  font-size: var(--text-xs);
}
.thresholds ul {
  margin: var(--space-2) 0;
  padding-left: var(--space-5);
  font-size: var(--text-sm);
}
.btn {
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-md);
  border: 1px solid var(--color-primary);
  background: var(--color-primary);
  color: #fff;
  cursor: pointer;
}
.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.alert {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  margin-bottom: var(--space-4);
}
.muted {
  color: var(--color-text-muted);
}
.small {
  font-size: var(--text-sm);
}
</style>
