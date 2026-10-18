<script setup>
import { computed, onMounted, ref } from 'vue'

import * as api from '../api/space'
import AiInsightPanel from '../components/common/AiInsightPanel.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()

const overview = ref(null)
const insights = ref(null)
const seats = ref(null)
const rooms = ref(null)
const gate = ref(null)
const departments = ref([])
const thresholds = ref(null)

const loading = ref(false)
const error = ref('')
const activeTab = ref('insights')

const TABS = [
  { key: 'insights', label: '空间洞察' },
  { key: 'seats', label: '座位使用' },
  { key: 'rooms', label: '研讨室' },
  { key: 'gate', label: '门禁人流' },
]

const SEVERITY_LABEL = { high: '需关注', medium: '建议改进', info: '参考' }

/** 统一包装接口调用：失败时给出原因，而不是静默显示一片空状态。 */
async function guard(fn) {
  try {
    return await fn()
  } catch (err) {
    const detail = err?.response?.data?.detail
    error.value = detail || err?.message || '加载失败'
    return null
  }
}

async function load() {
  loading.value = true
  error.value = ''
  const [a, b, c, d, e, f, g] = await Promise.all([
    guard(api.getSpaceOverview),
    guard(api.getSpaceInsights),
    guard(api.getSeatUsage),
    guard(api.getRoomUsage),
    guard(api.getGateFlow),
    guard(api.getDepartmentVisits),
    guard(api.getSpaceThresholds),
  ])
  if (a) overview.value = a
  if (b) insights.value = b
  if (c) seats.value = c
  if (d) rooms.value = d
  if (e) gate.value = e
  if (f) departments.value = f
  if (g) thresholds.value = g
  loading.value = false
}

async function recompute() {
  loading.value = true
  error.value = ''
  const data = await guard(api.refreshSpace)
  if (data) insights.value = data
  loading.value = false
}

/** 相对该组最大值的百分比宽度：不引图表库也能让所有柱按同一比例缩放。 */
function barWidth(value, series) {
  const max = Math.max(...(series || []).map((i) => i.count), 1)
  return `${Math.max((value / max) * 100, 1.5)}%`
}

const seatTotal = computed(() => seats.value?.total || 0)
const gateHours = computed(() => gate.value?.by_hour || [])
const peakHour = computed(() => {
  const list = gateHours.value
  if (!list.length) return null
  return list.reduce((a, b) => (b.count > a.count ? b : a))
})

onMounted(load)
</script>

<template>
  <div class="space-view">
    <header class="page-head">
      <div>
        <h1><AppIcon name="map-pin" :size="22" /> 空间使用分析</h1>
        <p class="sub">基于图书馆开放数据的历史快照：入馆高峰、座位区域分布、研讨室利用率与到馆频次结构</p>
      </div>
      <button v-if="auth.isAdmin" class="btn" :disabled="loading" @click="recompute">
        <AppIcon name="refresh-cw" :size="15" />
        {{ loading ? '分析中…' : '重新分析' }}
      </button>
    </header>

    <p v-if="error" class="alert">{{ error }}</p>

    <!-- 数据边界：必须显眼，避免把历史快照当成实时空位 -->
    <p v-if="overview?.note" class="scope-note">
      <AppIcon name="clipboard-list" :size="14" />
      {{ overview.note }}
    </p>

    <section v-if="overview" class="stat-row">
      <div class="stat">
        <span class="num">{{ overview.seats.toLocaleString() }}</span>
        <span class="lbl">座位预约</span>
      </div>
      <div class="stat">
        <span class="num">{{ overview.rooms.toLocaleString() }}</span>
        <span class="lbl">研讨室预约</span>
      </div>
      <div class="stat">
        <span class="num">{{ overview.gate.toLocaleString() }}</span>
        <span class="lbl">门禁刷卡</span>
      </div>
      <div class="stat">
        <span class="num">{{ overview.readers.toLocaleString() }}</span>
        <span class="lbl">入馆人次覆盖读者</span>
      </div>
      <div class="stat">
        <span class="num">{{ overview.exam.toLocaleString() }}</span>
        <span class="lbl">备考联盟登记</span>
      </div>
      <div class="stat">
        <span class="num">{{ overview.insights }}</span>
        <span class="lbl">空间洞察</span>
      </div>
    </section>

    <nav class="tabs">
      <button
        v-for="tab in TABS"
        :key="tab.key"
        :class="{ active: activeTab === tab.key }"
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
      </button>
    </nav>

    <!-- ---------------- 空间洞察 ---------------- -->
    <section v-if="activeTab === 'insights'" class="panel-stack">
      <!-- AI 解读置顶：先给结论与建议，下面的确定性洞察与阈值是它的数据依据。
           空间解读是管理员决策辅助，后端接口也只对管理员开放；学生端不展示这张卡。 -->
      <AiInsightPanel
        v-if="auth.isAdmin"
        scope="space"
        :can-generate="auth.isAdmin"
        hint="尚未生成空间解读。管理员可点右上角按钮，让 AI 基于本页的空间数据写一段分析与建议。"
      />

      <p v-if="!insights?.items?.length" class="empty">暂无空间洞察。</p>
      <article v-for="item in insights?.items || []" :key="item.kind" class="insight">
        <div class="insight-head">
          <span class="sev" :class="item.severity">{{ SEVERITY_LABEL[item.severity] || '参考' }}</span>
          <h3>{{ item.title }}</h3>
        </div>
        <p class="detail">{{ item.detail }}</p>
        <details v-if="item.evidence">
          <summary>查看数据依据</summary>
          <pre>{{ JSON.stringify(item.evidence, null, 2) }}</pre>
        </details>
      </article>

      <div v-if="thresholds" class="thresholds">
        <h4>判定阈值（可复核）</h4>
        <ul>
          <li>高峰小时：达到最忙小时的 {{ (thresholds.peak_hour_ratio * 100).toFixed(0) }}%</li>
          <li>低谷小时：低于最忙小时的 {{ (thresholds.quiet_hour_ratio * 100).toFixed(0) }}%</li>
          <li>区域失衡：最热 / 最冷 ≥ {{ thresholds.area_imbalance_ratio }}×</li>
          <li>超时签退预警：≥ {{ (thresholds.timeout_rate_alert * 100).toFixed(0) }}%</li>
          <li>预约未到预警：≥ {{ (thresholds.release_rate_alert * 100).toFixed(0) }}%</li>
        </ul>
      </div>
    </section>

    <!-- ---------------- 座位使用 ---------------- -->
    <section v-else-if="activeTab === 'seats'" class="panel-stack">
      <p v-if="!seatTotal" class="empty">暂无座位预约数据。</p>
      <template v-else>
        <div class="grid">
          <div class="card">
            <h4>按区域</h4>
            <div v-for="row in seats.by_area" :key="row.label" class="bar-row">
              <span class="bar-label">{{ row.label }}区</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, seats.by_area) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
          <div class="card">
            <h4>按时段</h4>
            <div v-for="row in seats.by_slot" :key="row.label" class="bar-row">
              <span class="bar-label">{{ row.label }}</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, seats.by_slot) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
          <div class="card">
            <h4>按楼层</h4>
            <div v-for="row in seats.by_floor" :key="row.label" class="bar-row">
              <span class="bar-label">{{ row.label }}F</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, seats.by_floor) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
          <div class="card">
            <h4>按状态</h4>
            <div v-for="row in seats.by_status" :key="row.label" class="bar-row">
              <span class="bar-label">{{ row.label }}</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, seats.by_status) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
        </div>
        <p class="meta">
          数据区间 {{ seats.date_range.from }} → {{ seats.date_range.to }} · 共
          {{ seatTotal.toLocaleString() }} 条预约
        </p>
      </template>
    </section>

    <!-- ---------------- 研讨室 ---------------- -->
    <section v-else-if="activeTab === 'rooms'" class="panel-stack">
      <p v-if="!rooms?.rooms?.length" class="empty">暂无研讨室预约数据。</p>
      <template v-else>
        <table class="tbl">
          <thead>
            <tr>
              <th>研讨室</th>
              <th>预约次数</th>
              <th>平均到组人数</th>
              <th>占比</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rooms.rooms" :key="row.room">
              <td>{{ row.room }}</td>
              <td>{{ row.bookings.toLocaleString() }}</td>
              <td>{{ row.avg_members }}</td>
              <td>
                <span class="bar inline"
                  ><i
                    :style="{
                      width: barWidth(
                        { count: row.bookings },
                        rooms.rooms.map((r) => ({ count: r.bookings })),
                      ),
                    }"
                /></span>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="meta">
          共 {{ rooms.total.toLocaleString() }} 条预约 · 数据区间 {{ rooms.date_range.from }} →
          {{ rooms.date_range.to }}
        </p>
      </template>
    </section>

    <!-- ---------------- 门禁人流 ---------------- -->
    <section v-else class="panel-stack">
      <p v-if="!gate?.by_hour?.length" class="empty">暂无门禁数据。</p>
      <template v-else>
        <div class="card">
          <h4>
            分时入馆
            <small v-if="peakHour"
              >最忙 {{ peakHour.label }}（{{ peakHour.count.toLocaleString() }} 次）</small
            >
          </h4>
          <div class="hours">
            <div v-for="row in gateHours" :key="row.label" class="hour-col">
              <span class="hour-bar" :style="{ height: barWidth(row.count, gateHours) }" />
              <span class="hour-lbl">{{ row.label.slice(0, 2) }}</span>
            </div>
          </div>
        </div>

        <div class="grid">
          <div class="card">
            <h4>按通道</h4>
            <div v-for="row in gate.by_gate" :key="row.label" class="bar-row">
              <span class="bar-label">{{ row.label }}</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, gate.by_gate) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
          <div class="card">
            <h4>
              按院系（刷卡次数）
              <small v-if="gate.department_coverage?.truncated">
                前 {{ gate.department_coverage.listed_departments }} / 共
                {{ gate.department_coverage.distinct_departments }} 个院系，另有
                {{ gate.department_coverage.other_departments_records.toLocaleString() }}
                次未列出
              </small>
            </h4>
            <div v-for="row in gate.by_department" :key="row.label" class="bar-row">
              <span class="bar-label" :title="row.label">{{ row.label }}</span>
              <span class="bar"><i :style="{ width: barWidth(row.count, gate.by_department) }" /></span>
              <span class="bar-num">{{ row.count.toLocaleString() }}</span>
            </div>
          </div>
        </div>

        <div class="card">
          <h4>到馆频次结构</h4>
          <div class="kv">
            <span
              >覆盖读者 <b>{{ (gate.visit_stats.readers || 0).toLocaleString() }}</b></span
            >
            <span
              >累计到馆 <b>{{ (gate.visit_stats.total_visits || 0).toLocaleString() }}</b> 次</span
            >
            <span
              >人均 <b>{{ gate.visit_stats.avg_visits }}</b> 次</span
            >
            <span
              >中位数 <b>{{ gate.visit_stats.median_visits }}</b> 次</span
            >
            <span
              >到馆 ≥100 次 <b>{{ (gate.visit_stats.heavy_readers || 0).toLocaleString() }}</b> 人</span
            >
          </div>
          <p class="hint">
            人均远高于中位数，说明使用集中在少数重度读者身上 —— 这是「空间服务如何触达低频用户」的切入点。
          </p>
        </div>

        <div class="card">
          <h4>院系到馆总量（院系级汇总，非个人排行）</h4>
          <div v-for="row in departments" :key="row.label" class="bar-row">
            <span class="bar-label" :title="row.label">{{ row.label }}</span>
            <span class="bar"><i :style="{ width: barWidth(row.count, departments) }" /></span>
            <span class="bar-num">{{ row.count.toLocaleString() }}</span>
          </div>
        </div>

        <p class="meta">
          门禁数据区间 {{ gate.date_range.from }} → {{ gate.date_range.to }} · 共
          {{ gate.total.toLocaleString() }} 次刷卡
        </p>
      </template>
    </section>
  </div>
</template>

<style scoped>
.space-view {
  padding: 24px 28px 48px;
  max-width: 1180px;
  margin: 0 auto;
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}
.page-head h1 {
  font-size: 20px;
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 4px;
}
.sub {
  color: var(--color-text-muted);
  font-size: 13px;
  margin: 0;
}
.alert {
  background: #fdecec;
  border: 1px solid #f3b8b8;
  color: #a02525;
  border-radius: var(--radius-md);
  padding: 10px 14px;
  font-size: 13px;
  margin-bottom: 12px;
}
.scope-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  background: #f2f6fb;
  border: 1px solid #cfdff0;
  color: #37506c;
  border-radius: var(--radius-md);
  padding: 10px 14px;
  font-size: 12.5px;
  line-height: 1.6;
  margin: 0 0 16px;
}
.stat-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 18px;
}
.stat {
  flex: 1 1 150px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.stat .num {
  font-size: 20px;
  font-weight: 600;
}
.stat .lbl {
  font-size: 12px;
  color: var(--color-text-muted);
}
.tabs {
  display: flex;
  gap: 6px;
  border-bottom: 1px solid var(--color-border);
  margin-bottom: 18px;
}
.tabs button {
  background: none;
  border: none;
  padding: 9px 14px;
  font-size: 13.5px;
  color: var(--color-text-muted);
  cursor: pointer;
  border-bottom: 2px solid transparent;
}
.tabs button.active {
  color: var(--color-primary);
  border-bottom-color: var(--color-primary);
  font-weight: 600;
}
.panel-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.insight {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 14px 16px;
}
.insight-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.insight-head h3 {
  font-size: 14.5px;
  margin: 0;
}
.sev {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 20px;
  white-space: nowrap;
}
.sev.high {
  background: #fdecec;
  color: #a02525;
}
.sev.medium {
  background: #fff6e5;
  color: #8a5a00;
}
.sev.info {
  background: #eef4fb;
  color: #37506c;
}
.detail {
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-text);
  margin: 0;
}
details {
  margin-top: 8px;
}
details summary {
  font-size: 12px;
  color: var(--color-text-muted);
  cursor: pointer;
}
pre {
  background: #f7f8fa;
  border-radius: var(--radius-md);
  padding: 10px;
  font-size: 11.5px;
  overflow-x: auto;
  max-height: 220px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 12px;
}
.card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 14px 16px;
}
.card h4 {
  font-size: 13.5px;
  margin: 0 0 10px;
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.card h4 small {
  font-size: 11.5px;
  color: var(--color-text-muted);
  font-weight: 400;
}
.bar-row {
  display: grid;
  grid-template-columns: 118px 1fr 68px;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  margin-bottom: 6px;
}
.bar-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--color-text-muted);
}
.bar {
  display: block;
  height: 9px;
  background: #eef0f3;
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.bar.inline {
  height: 8px;
}
.bar i {
  display: block;
  height: 100%;
  background: var(--color-primary);
  border-radius: var(--radius-sm);
}
.bar-num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--color-text);
}
.hours {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 150px;
}
.hour-col {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  height: 100%;
  gap: 4px;
}
.hour-bar {
  width: 100%;
  background: var(--color-primary);
  border-radius: var(--radius-sm) var(--radius-sm) 0 0;
  min-height: 2px;
}
.hour-lbl {
  font-size: 10.5px;
  color: var(--color-text-muted);
}
.kv {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  font-size: 12.5px;
  color: var(--color-text-muted);
}
.kv b {
  color: var(--color-text);
}
.hint {
  font-size: 12px;
  color: var(--color-text-muted);
  margin: 10px 0 0;
  line-height: 1.6;
}
.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  overflow: hidden;
}
.tbl th,
.tbl td {
  text-align: left;
  padding: 9px 12px;
  border-bottom: 1px solid var(--color-border);
}
.tbl th {
  font-size: 12px;
  color: var(--color-text-muted);
  font-weight: 600;
}
.tbl td:nth-child(2),
.tbl td:nth-child(3) {
  font-variant-numeric: tabular-nums;
}
.tbl td:last-child {
  width: 180px;
}
.thresholds {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 12px 16px;
}
.thresholds h4 {
  font-size: 13px;
  margin: 0 0 8px;
}
.thresholds ul {
  margin: 0;
  padding-left: 18px;
  font-size: 12.5px;
  color: var(--color-text-muted);
  line-height: 1.9;
}
.empty,
.meta {
  font-size: 12.5px;
  color: var(--color-text-muted);
  margin: 0;
}
</style>
