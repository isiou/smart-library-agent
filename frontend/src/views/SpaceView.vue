<script setup>
import { computed, onMounted, ref } from 'vue'
import * as api from '../api/space'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import AiInsightPanel from '../components/common/AiInsightPanel.vue'
import SpaceChart from '../components/space/SpaceChart.vue'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import { notify } from '../composables/useNotice'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()

const overview = ref(null)
const insights = ref(null)
const seats = ref(null)
const rooms = ref(null)
const gate = ref(null)
const departments = ref([])
const thresholds = ref(null)

// 整页加载态由本视图自己管：一次 `load()` 并发发七个请求，守卫实例的 `loading`
// 会在第一个响应回来时就复位，页面会提前显示「分析完成」。
const loading = ref(false)
const activeTab = ref('insights')
const confirmRecompute = ref(false)
const recomputeBusy = ref(false)
const recomputeError = ref('')

const TABS = [
  { key: 'insights', label: '空间洞察' },
  { key: 'seats', label: '座位使用' },
  { key: 'rooms', label: '研讨室' },
  { key: 'gate', label: '门禁人流' },
]

const SEVERITY_LABEL = { high: '需关注', medium: '建议改进', info: '参考' }

const { error, run } = useAsyncGuard('加载失败')

async function load() {
  loading.value = true
  error.value = ''
  // 七个请求取的是七块不同数据，必须留默认的非 `latest`：否则先发起的几个
  // 会被后来的序号判成过期，页面只剩最后一块数据。
  const [a, b, c, d, e, f, g] = await Promise.all([
    run(api.getSpaceOverview),
    run(api.getSpaceInsights),
    run(api.getSeatUsage),
    run(api.getRoomUsage),
    run(api.getGateFlow),
    run(api.getDepartmentVisits),
    run(api.getSpaceThresholds),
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

function askRecompute() {
  recomputeError.value = ''
  confirmRecompute.value = true
}

async function recompute() {
  recomputeBusy.value = true
  recomputeError.value = ''
  const data = await run(api.refreshSpace, { latest: true })
  recomputeBusy.value = false
  if (!data) {
    recomputeError.value = error.value || '重新分析失败，请重试'
    return
  }
  // refreshSpace 只重算 AI 洞察；重算成功后整体刷新一次，让 7 块数据保持一致。
  // 确认动作成功后才关闭弹窗，失败时错误留在确认框内，可直接重试。
  confirmRecompute.value = false
  notify('空间洞察已重新分析')
  await load()
}

const seatTotal = computed(() => seats.value?.total || 0)
// 首次加载与「重新分析」共用 `loading`：重算时数据还在，只有首次进入才需要加载态，
// 否则点一次「重新分析」整页会闪回「加载中」。
const booting = computed(() => loading.value && !overview.value)
const gateHours = computed(() => gate.value?.by_hour || [])
const peakHour = computed(() => {
  const list = gateHours.value
  if (!list.length) return null
  return list.reduce((a, b) => (b.count > a.count ? b : a))
})

function horizontalBar(rows, { suffix = '', unit = '次' } = {}) {
  return {
    grid: {
      left: 8,
      right: 28,
      top: 8,
      bottom: 8,
      outerBoundsMode: 'same',
      outerBoundsContain: 'axisLabel',
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      valueFormatter: (value) => `${Number(value).toLocaleString()} ${unit}`,
    },
    xAxis: { type: 'value' },
    yAxis: {
      type: 'category',
      inverse: true,
      data: rows.map((row) => `${row.label}${suffix}`),
      axisLabel: { width: 120, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        data: rows.map((row) => row.count),
        barMaxWidth: 16,
        itemStyle: { borderRadius: [0, 4, 4, 0] },
      },
    ],
  }
}

function verticalBar(rows, { suffix = '', unit = '次' } = {}) {
  return {
    grid: {
      left: 8,
      right: 20,
      top: 16,
      bottom: 8,
      outerBoundsMode: 'same',
      outerBoundsContain: 'axisLabel',
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      valueFormatter: (value) => `${Number(value).toLocaleString()} ${unit}`,
    },
    xAxis: {
      type: 'category',
      data: rows.map((row) => `${row.label}${suffix}`),
      axisLabel: { interval: 0, rotate: rows.length > 8 ? 30 : 0 },
    },
    yAxis: { type: 'value' },
    series: [
      {
        type: 'bar',
        data: rows.map((row) => row.count),
        barMaxWidth: 24,
        itemStyle: { borderRadius: [4, 4, 0, 0] },
      },
    ],
  }
}

function hourLine(rows) {
  return {
    grid: {
      left: 8,
      right: 20,
      top: 16,
      bottom: 8,
      outerBoundsMode: 'same',
      outerBoundsContain: 'axisLabel',
    },
    tooltip: { trigger: 'axis', valueFormatter: (value) => `${Number(value).toLocaleString()} 人次` },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: rows.map((row) => row.label),
      axisLabel: { interval: Math.max(0, Math.floor(rows.length / 8) - 1) },
    },
    yAxis: { type: 'value' },
    series: [
      {
        type: 'line',
        data: rows.map((row) => row.count),
        symbolSize: 5,
        lineStyle: { width: 2 },
        areaStyle: { opacity: 0.12 },
      },
    ],
  }
}

function donut(rows, { unit = '次' } = {}) {
  return {
    tooltip: {
      trigger: 'item',
      formatter: (params) =>
        `${params.name}<br/>${Number(params.value).toLocaleString()} ${unit}（${params.percent}%）`,
    },
    legend: { bottom: 0, type: 'scroll', itemWidth: 10, itemHeight: 10 },
    series: [
      {
        type: 'pie',
        radius: ['45%', '70%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        label: { show: false },
        data: rows.map((row) => ({ name: row.label, value: row.count })),
      },
    ],
  }
}

const seatAreaOption = computed(() => donut(seats.value?.by_area || []))
const seatFloorOption = computed(() => verticalBar(seats.value?.by_floor || [], { suffix: 'F' }))
const seatSlotOption = computed(() => horizontalBar(seats.value?.by_slot || []))
const seatStatusOption = computed(() => donut(seats.value?.by_status || []))
const gateHourOption = computed(() => hourLine(gateHours.value))
const gateOption = computed(() => horizontalBar(gate.value?.by_gate || []))

/** 「使用集中在少数重度读者」只在人均显著高于中位数时成立，不能无条件写死。 */
const visitConcentrated = computed(() => {
  const stats = gate.value?.visit_stats
  const avg = Number(stats?.avg_visits)
  const median = Number(stats?.median_visits)
  return Number.isFinite(avg) && Number.isFinite(median) && median > 0 && avg >= median * 1.5
})
const departmentGateOption = computed(() => horizontalBar(gate.value?.by_department || [], { unit: '次' }))
const departmentVisitOption = computed(() => horizontalBar(departments.value || [], { unit: '人次' }))
const roomOption = computed(() =>
  horizontalBar((rooms.value?.rooms || []).map((room) => ({ label: room.room, count: room.bookings }))),
)

onMounted(load)
</script>

<template>
  <div class="space-view">
    <header class="page-head">
      <div>
        <p class="eyebrow">特色服务 · 空间数据</p>
        <h1>空间使用分析</h1>
        <p class="page-subtitle">汇集座位、研讨室与门禁数据，分析空间使用情况</p>
      </div>
      <button v-if="auth.isAdmin" class="btn" :disabled="loading || recomputeBusy" @click="askRecompute">
        <AppIcon name="refresh-cw" :size="15" />
        {{ loading || recomputeBusy ? '分析中…' : '重新分析' }}
      </button>
    </header>

    <div v-if="error" class="alert" role="alert">
      <span>{{ error }}</span>
      <span class="banner-actions">
        <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
        <button class="btn btn-ghost btn-sm" type="button" @click="error = ''">关闭</button>
      </span>
    </div>

    <p v-if="booting" class="empty">正在加载空间数据…</p>

    <section v-else-if="overview" class="stat-row">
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

    <!-- 视图切换：保留 <nav> 导航地标，按钮用 aria-pressed 表达当前视图（不声明 tab 角色：
        tabs 模式需 tabpanel + 方向键，这里不满足）。 -->
    <nav v-if="!booting" class="tabs space-tabs" aria-label="空间数据视图">
      <button
        v-for="tab in TABS"
        :key="tab.key"
        :class="{ active: activeTab === tab.key }"
        :aria-pressed="activeTab === tab.key"
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
      </button>
    </nav>

    <!-- 空间洞察 -->
    <section v-if="!booting && activeTab === 'insights'" class="panel-stack">
      <!-- AI 解读置顶：先给结论与建议，下面的确定性洞察与阈值是它的数据依据。
           空间解读是管理员决策辅助，后端端点也只对管理员开放；学生端不展示这张卡。 -->
      <AiInsightPanel
        v-if="auth.isAdmin"
        scope="space"
        :can-generate="auth.isAdmin"
        hint="点击「生成解读」，基于本页空间数据生成分析"
      />

      <div v-if="gate?.by_hour?.length || seats?.by_area?.length" class="grid">
        <div v-if="gate?.by_hour?.length" class="card">
          <h4>
            分时入馆
            <small v-if="peakHour"
              >最忙 {{ peakHour.label }}（{{ peakHour.count.toLocaleString() }} 人次）</small
            >
          </h4>
          <SpaceChart :option="gateHourOption" height="220px" label="分时入馆人次" />
        </div>
        <div v-if="seats?.by_area?.length" class="card">
          <h4>座位区域分布</h4>
          <SpaceChart :option="seatAreaOption" height="220px" label="座位区域分布" />
        </div>
      </div>

      <p v-if="!insights?.items?.length" class="empty">暂无空间洞察</p>
      <article v-for="item in insights?.items || []" :key="item.kind" class="insight">
        <div class="insight-head">
          <span class="sev" :class="item.severity">{{ SEVERITY_LABEL[item.severity] || '参考' }}</span>
          <h3>{{ item.title }}</h3>
        </div>
        <p class="detail">{{ item.detail }}</p>
        <details v-if="item.evidence">
          <summary>查看统计明细</summary>
          <pre>{{ JSON.stringify(item.evidence, null, 2) }}</pre>
        </details>
      </article>

      <details v-if="thresholds" class="thresholds">
        <summary>判定阈值</summary>
        <ul>
          <li>高峰小时：达到最忙小时的 {{ (thresholds.peak_hour_ratio * 100).toFixed(0) }}%</li>
          <li>低谷小时：低于最忙小时的 {{ (thresholds.quiet_hour_ratio * 100).toFixed(0) }}%</li>
          <li>区域失衡：最热 / 最冷 ≥ {{ thresholds.area_imbalance_ratio }}×</li>
          <li>超时签退预警：≥ {{ (thresholds.timeout_rate_alert * 100).toFixed(0) }}%</li>
          <li>预约未到预警：≥ {{ (thresholds.release_rate_alert * 100).toFixed(0) }}%</li>
        </ul>
      </details>
    </section>

    <!-- 座位使用 -->
    <section v-else-if="!booting && activeTab === 'seats'" class="panel-stack">
      <p v-if="!seatTotal" class="empty">暂无座位预约数据</p>
      <template v-else>
        <div class="grid">
          <div class="card">
            <h4>按区域</h4>
            <SpaceChart :option="seatAreaOption" height="240px" label="座位预约区域分布" />
          </div>
          <div class="card">
            <h4>按时段</h4>
            <SpaceChart :option="seatSlotOption" height="240px" label="座位预约时段分布" />
          </div>
          <div class="card">
            <h4>按楼层</h4>
            <SpaceChart :option="seatFloorOption" height="240px" label="座位预约楼层分布" />
          </div>
          <div class="card">
            <h4>按状态</h4>
            <SpaceChart :option="seatStatusOption" height="240px" label="座位预约状态分布" />
          </div>
        </div>
        <p class="meta">
          数据区间 {{ seats.date_range.from }} → {{ seats.date_range.to }} · 共
          {{ seatTotal.toLocaleString() }} 条预约
        </p>
      </template>
    </section>

    <!-- 研讨室 -->
    <section v-else-if="!booting && activeTab === 'rooms'" class="panel-stack">
      <p v-if="!rooms?.rooms?.length" class="empty">暂无研讨室预约数据</p>
      <template v-else>
        <div class="card">
          <h4>各研讨室预约次数</h4>
          <SpaceChart :option="roomOption" height="320px" label="各研讨室预约次数" />
        </div>
        <table class="tbl">
          <thead>
            <tr>
              <th scope="col">研讨室</th>
              <th scope="col">预约次数</th>
              <th scope="col">平均到组人数</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rooms.rooms" :key="row.room">
              <td>{{ row.room }}</td>
              <td>{{ row.bookings.toLocaleString() }}</td>
              <td>{{ row.avg_members }}</td>
            </tr>
          </tbody>
        </table>
        <p class="meta">
          共 {{ rooms.total.toLocaleString() }} 条预约 · 数据区间 {{ rooms.date_range.from }} →
          {{ rooms.date_range.to }}
        </p>
      </template>
    </section>

    <!-- 门禁人流 -->
    <section v-else-if="!booting" class="panel-stack">
      <p v-if="!gate?.by_hour?.length" class="empty">暂无门禁数据</p>
      <template v-else>
        <div class="card">
          <h4>
            分时入馆
            <small v-if="peakHour"
              >最忙 {{ peakHour.label }}（{{ peakHour.count.toLocaleString() }} 次）</small
            >
          </h4>
          <SpaceChart :option="gateHourOption" height="280px" label="分时入馆人次" />
        </div>

        <div class="grid">
          <div class="card">
            <h4>按通道</h4>
            <SpaceChart :option="gateOption" height="260px" label="各通道刷卡次数" />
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
            <SpaceChart :option="departmentGateOption" height="320px" label="各院系刷卡次数" />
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
          <p v-if="visitConcentrated" class="hint">
            人均远高于中位数，说明使用集中在少数重度读者，可作为提升低频读者服务的切入点
          </p>
        </div>

        <div class="card">
          <h4>院系到馆总量（按院系汇总）</h4>
          <SpaceChart :option="departmentVisitOption" height="320px" label="各院系到馆人次" />
        </div>

        <p class="meta">
          门禁数据区间 {{ gate.date_range.from }} → {{ gate.date_range.to }} · 共
          {{ gate.total.toLocaleString() }} 次刷卡
        </p>
      </template>
    </section>
    <ConfirmDialog
      :show="confirmRecompute"
      title="重新分析空间数据"
      message="重新分析会重新生成 AI 空间洞察，可能产生模型调用费用。确定继续吗？"
      :busy="recomputeBusy"
      :error="recomputeError"
      @confirm="recompute"
      @cancel="confirmRecompute = false"
    />
  </div>
</template>

<style scoped>
.space-view {
  padding: var(--space-6) var(--space-7) var(--space-12);
  max-width: var(--content-max);
  margin: 0 auto;
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: 14px;
}

.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-1);
}

.alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  background: var(--color-error-bg);
  border: 1px solid var(--color-error);
  color: var(--color-error-text);
  border-radius: var(--radius-md);
  padding: 10px 14px;
  font-size: var(--text-sm);
  margin-bottom: var(--space-3);
}

.banner-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

.stat-row {
  display: grid;
  /* auto-fill 而不是 auto-fit：6 项在中等宽度下排成 5+1 时，auto-fit 会把
     第二行唯一的项拉成整行宽；auto-fill 保留空轨道，卡片宽度才一致。 */
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
  margin-bottom: 18px;
}

.stat {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-3) 14px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.stat .num {
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
}

.stat .lbl {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

/* 页签的容器与按钮形状走共享的 `.tabs`（style.css）。
   本页排版整体小一号，所以只列与共享那条不同的四项，不重定义共享选择器。 */
.space-tabs {
  gap: 6px;
  margin-bottom: 18px;
}

.space-tabs button {
  padding: 9px 14px;
  font-size: var(--text-sm);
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
  padding: 14px var(--space-4);
}

.insight-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: 6px;
}

.insight-head h3 {
  font-size: var(--text-base);
  margin: 0;
}

.sev {
  font-size: var(--text-xs);
  padding: 2px 7px;
  border-radius: var(--radius-xl);
  white-space: nowrap;
}

.sev.high {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.sev.medium {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.sev.info {
  background: var(--color-info-bg);
  color: var(--color-info-text);
}

.detail {
  font-size: var(--text-sm);
  line-height: var(--leading-loose);
  color: var(--color-text);
  margin: 0;
}

details {
  margin-top: var(--space-2);
}

details summary {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  cursor: pointer;
}

pre {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
  padding: 10px;
  font-size: var(--text-xs);
  overflow-x: auto;
  max-height: 220px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: var(--space-3);
}

/* 卡片外壳（底色 / 描边 / 圆角 / 内边距）走共享的 `.card`（style.css），
   这里只留本页的标题排版。 */
.card h4 {
  font-size: var(--text-sm);
  margin: 0 0 10px;
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
}

.card h4 small {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  font-weight: var(--weight-regular);
}

.kv {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.kv b {
  color: var(--color-text);
}

.hint {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: 10px 0 0;
  line-height: var(--leading-body);
}

.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-sm);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  overflow: hidden;
}

.tbl th,
.tbl td {
  text-align: left;
  padding: 9px var(--space-3);
  border-bottom: 1px solid var(--color-border);
}

.tbl th {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  font-weight: var(--weight-semibold);
}

.tbl td:nth-child(2),
.tbl td:nth-child(3) {
  font-variant-numeric: tabular-nums;
}

.tbl td:last-child {
  width: 180px;
}

.thresholds summary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  padding: 5px var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  list-style: none;
}

.thresholds summary::-webkit-details-marker {
  display: none;
}

.thresholds summary::before {
  content: '▸';
  font-size: var(--text-2xs);
  transition: transform var(--transition-fast);
}

.thresholds[open] summary::before {
  transform: rotate(90deg);
}

.thresholds summary:hover {
  border-color: var(--color-text-muted);
  color: var(--color-text);
}

.thresholds ul {
  margin: 10px 0 0;
  padding: var(--space-3) var(--space-4) var(--space-3) 34px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  line-height: 1.9;
}

.empty,
.meta {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: 0;
}

/* 窄屏适配：平板以下收内边距，页头改为上下排，表格转横向滚动，
   避免多列数据把视口撑破。 */
@media (max-width: 767px) {
  .space-view {
    padding: var(--space-4) 14px var(--space-8);
  }

  .page-head {
    flex-direction: column;
    align-items: flex-start;
  }

  .stat {
    flex: 1 1 calc(50% - 5px);
  }

  .tbl {
    display: block;
    overflow-x: auto;
  }

  .grid {
    grid-template-columns: 1fr;
  }
}
</style>
