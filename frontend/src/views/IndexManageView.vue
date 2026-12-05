<script setup>
/** 索引管理独立页：三类向量集合的状态、重建任务、覆盖率与异常处理 */
import { computed, onMounted, ref } from 'vue'
import * as api from '../api/admin'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import TaskStatus from '../components/common/TaskStatus.vue'
import ChartPanel from '../components/space/SpaceChart.vue'
import { useBackgroundTask } from '../composables/useBackgroundTask'
import { formatDateTime, formatNumber } from '../utils/format'
import { CHART_COLORS, CHART_STATUS_COLORS } from '../utils/chartTheme'

const indexStatus = ref(null)
const indexLoading = ref(false)
const indexError = ref('')
const indexNotice = ref('')
const indexStarting = ref(false)

// 索引任务的状态端点不在管理员任务表上，用 pollFn 自带读取器；快照字段由 composable 归一化成 BackgroundTaskOut 形状
const indexTask = useBackgroundTask()
const indexJobDismissed = ref(false)
const indexJob = computed(() => (indexJobDismissed.value ? null : indexTask.task.value))
const indexBusy = computed(() => indexStarting.value || indexTask.running.value)

const indexPercent = computed(() => {
  const job = indexJob.value
  if (!job?.total) return job?.status === 'done' ? 100 : 0
  return Math.min(100, Math.round((job.done / job.total) * 100))
})

// 已耗时按任务自带的 started_at 就地换算：轮询每 1.5s 更新一次 indexJob， 计算属性随之刷新，不需要额外的秒级定时器；started_at 缺失时按 0 显示
const indexJobElapsed = computed(() => {
  const started = indexJob.value?.started_at ? new Date(indexJob.value.started_at).getTime() : NaN
  return Number.isFinite(started) ? Math.max(0, Math.round((Date.now() - started) / 1000)) : 0
})

const indexHealthBadge = computed(() => ({
  healthy: 'badge-success',
  incomplete: 'badge-warning',
  attention: 'badge-error',
  error: 'badge-error',
  empty: 'badge-info',
}))

/** 公开索引与归档保留分开统计 */
const indexOverview = computed(() => {
  const collections = indexStatus.value?.collections || []
  const special = collections.find((item) => item.key === 'special_collections')
  let entries = 0
  let indexed = 0
  let vectors = 0
  for (const item of collections) {
    if (item.key === 'special_collections') {
      entries += item.public || 0
      indexed += item.public_indexed ?? item.public ?? 0
      vectors += item.public_vectors || 0
    } else {
      entries += item.total || 0
      indexed += item.indexed || 0
      vectors += item.vector_count || 0
    }
  }
  return {
    entries,
    indexed,
    unindexed: Math.max(entries - indexed, 0),
    vectors,
    archived: special?.archived || 0,
    archivedVectors: special?.archived_vectors || 0,
    pending:
      (indexStatus.value?.summary?.orphan_vectors || 0) + (indexStatus.value?.summary?.missing_entries || 0),
  }
})

const indexCoverageOption = computed(() => {
  const rows = []
  for (const item of indexStatus.value?.collections || []) {
    if (item.key === 'special_collections') {
      const total = item.public || 0
      const indexed = item.public_indexed ?? total
      rows.push({ label: '特藏公开', indexed, unindexed: Math.max(total - indexed, 0), total })
    } else {
      rows.push({
        label: item.label,
        indexed: item.indexed || 0,
        unindexed: item.unindexed || 0,
        total: item.total || 0,
      })
    }
  }
  const percent = (row, value) => (row.total ? Math.round((value / row.total) * 1000) / 10 : 0)
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const row = rows[params[0]?.dataIndex]
        if (!row) return ''
        return `${row.label}<br/>已索引 ${row.indexed} / 共 ${row.total} 条`
      },
    },
    legend: { top: 0, data: ['已索引', '未索引'] },
    grid: { left: 72, right: 24, top: 34, bottom: 18 },
    xAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    yAxis: { type: 'category', data: rows.map((row) => row.label) },
    series: [
      {
        name: '已索引',
        type: 'bar',
        stack: 'total',
        barWidth: 18,
        data: rows.map((row) => ({
          value: percent(row, row.indexed),
          label: {
            show: true,
            position: 'inside',
            formatter: `${row.indexed}/${row.total}`,
            color: CHART_STATUS_COLORS.onPrimary,
            fontSize: 11,
          },
        })),
        itemStyle: { color: CHART_STATUS_COLORS.running },
      },
      {
        name: '未索引',
        type: 'bar',
        stack: 'total',
        barWidth: 18,
        data: rows.map((row) => percent(row, row.unindexed)),
        itemStyle: { color: CHART_STATUS_COLORS.warning },
      },
    ],
  }
})

const indexDistributionOption = computed(() => {
  const data = []
  for (const item of indexStatus.value?.collections || []) {
    if (item.key === 'special_collections') {
      data.push({ name: '特藏公开', value: item.public_vectors || 0 })
    } else {
      data.push({ name: item.label, value: item.vector_count || 0 })
    }
  }
  return {
    color: [CHART_COLORS[0], CHART_COLORS[2], CHART_COLORS[3]],
    tooltip: { trigger: 'item', formatter: '{b}<br/>{c} 个向量（{d}%）' },
    legend: { bottom: 0, type: 'scroll' },
    series: [
      {
        type: 'pie',
        radius: ['46%', '70%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        minAngle: 3,
        label: { formatter: '{b}\n{c}' },
        data,
      },
    ],
  }
})

/** 索引任务的轮询接线：done/failed 终态都换成结果摘要并静默刷新状态 */
const indexJobWatch = {
  pollFn: (jobId) => api.getIndexJob(jobId),
  /** Done信息 */
  async onDone(_result, job) {
    indexNotice.value = jobSummary(job)
    await fetchIndexStatus({ quiet: true })
  },
  /** 错误信息 */
  async onError(e, job) {
    if (job) {
      indexNotice.value = jobSummary(job)
      await fetchIndexStatus({ quiet: true })
      return
    }
    indexError.value = extractErrorMessage(e, '索引任务状态读取失败')
  },
}

/** jobSummary信息 */
function jobSummary(job) {
  const errors = (job?.results || []).reduce((sum, item) => sum + (item.errors || 0), 0)
  if (job?.status === 'failed') return `索引任务失败：${job.error || '未知错误'}`
  if (job?.status === 'done') {
    return errors ? `索引任务完成，但有 ${errors} 条失败` : '索引任务完成。'
  }
  return ''
}

/**
 * 抓取索引状态
 */
async function fetchIndexStatus({ quiet = false } = {}) {
  if (!quiet) indexLoading.value = true
  indexError.value = ''
  try {
    const data = await api.getIndexStatus()
    indexStatus.value = data
    if (data.active_job?.status === 'running') {
      // 进程里已有任务在跑（页面刚打开或换页回来）：直接接管轮询；同一任务 的重复发现由 composable 去重，不会起第二条循环
      indexJobDismissed.value = false
      indexTask.poll(data.active_job.id, indexJobWatch)
    }
  } catch (e) {
    indexError.value = extractErrorMessage(e, '索引状态加载失败')
  } finally {
    if (!quiet) indexLoading.value = false
  }
}

/**
 * 启动索引Job信息
 *
 * @param promise 参数值
 *
 * @returns 处理结果
 */
async function startIndexJob(promise) {
  indexStarting.value = true
  indexError.value = ''
  indexNotice.value = ''
  try {
    const job = await promise
    indexNotice.value = '索引任务已启动，完成后会自动刷新状态。'
    indexJobDismissed.value = false
    // POST 成功即接管轮询；终态摘要与状态刷新由 indexJobWatch 接线， 进度、耗时（indexJobElapsed）仍读同一份任务快照
    indexTask.poll(job.id, indexJobWatch)
    // 统一确认约定：任务成功启动才算确认通过，确认弹窗由 runConfirm 关闭
    return true
  } finally {
    indexStarting.value = false
  }
}

/** 启动Rebuild信息 */
function startRebuild(collection) {
  return startIndexJob(api.rebuildIndex(collection))
}

/** 启动Rebuild信息 */
function startRebuildAll(includeSpecial) {
  return startIndexJob(api.rebuildAllIndexes(includeSpecial))
}

/**
 * 启动清理Orphans信息
 *
 * @returns 处理结果
 */
async function startCleanOrphans() {
  indexStarting.value = true
  indexError.value = ''
  indexNotice.value = ''
  try {
    const result = await api.cleanOrphanVectors()
    const failed = (result.collections || []).filter((item) => item.error)
    indexNotice.value = failed.length
      ? `已清理 ${result.deleted} 个孤儿向量，但有 ${failed.length} 个集合扫描失败。`
      : `已清理 ${result.deleted} 个孤儿向量。`
    await fetchIndexStatus({ quiet: true })
    return true
  } finally {
    indexStarting.value = false
  }
}

const confirmDialog = ref(null)
const confirmBusy = ref(false)
const confirmError = ref('')

/** ask确认信息 */
function askConfirm(
  message,
  action,
  { title = '确认操作', errorText = '操作失败', tone = 'neutral', confirmLabel = '确认' } = {},
) {
  confirmError.value = ''
  confirmBusy.value = false
  confirmDialog.value = { title, message, action, errorText, tone, confirmLabel }
}

/**
 * 运行确认信息
 */
async function runConfirm() {
  if (!confirmDialog.value) return
  confirmBusy.value = true
  confirmError.value = ''
  try {
    if (await confirmDialog.value.action()) confirmDialog.value = null
  } catch (e) {
    confirmError.value = extractErrorMessage(e, confirmDialog.value.errorText)
  } finally {
    confirmBusy.value = false
  }
}

/**
 * 确认Rebuild信息
 *
 * @param collection 参数值
 */
function confirmRebuild(collection) {
  const item = indexStatus.value?.collections?.find((row) => row.key === collection)
  if (!item) return
  const special = collection === 'special_collections'
  const message = special
    ? `将逐条重建 ${formatNumber(item.total)} 条特藏（含 ${formatNumber(item.archived || 0)} 条归档）`
    : `将逐条重建「${item.label}」的 ${formatNumber(item.total)} 条索引`
  askConfirm(message, () => startRebuild(collection), {
    title: `重建「${item.label}」索引`,
    errorText: '索引操作失败',
    confirmLabel: '开始重建',
  })
}

/**
 * 确认Rebuild信息
 *
 * @param includeSpecial 参数值
 */
function confirmRebuildAll(includeSpecial) {
  const labels = includeSpecial ? '知识库、规章制度与特藏' : '知识库与规章制度'
  const special = indexStatus.value?.collections?.find((row) => row.key === 'special_collections')
  const extra = includeSpecial
    ? `其中特藏 ${formatNumber(special?.total || 0)} 条（含归档 ${formatNumber(special?.archived || 0)} 条）`
    : ''
  askConfirm(
    `将先清空${labels}的全部向量，再逐条重建。清空后若嵌入失败，索引会保持为空，直到再次重建。${extra}`,
    () => startRebuildAll(includeSpecial),
    {
      title: includeSpecial ? '重建全部索引（含特藏）' : '重建全部索引（不含特藏）',
      errorText: '索引操作失败',
      tone: 'danger',
      confirmLabel: '清空并重建',
    },
  )
}

/** 确认清理Orphans信息 */
function confirmCleanOrphans() {
  const count = indexStatus.value?.summary?.orphan_vectors || 0
  askConfirm(
    count
      ? `将删除 ${formatNumber(count)} 个数据库里已不存在条目的向量；归档特藏向量不会被删除。`
      : '当前没有孤儿向量。',
    () => startCleanOrphans(),
    { title: '清理孤儿向量', errorText: '索引操作失败', tone: 'danger', confirmLabel: '清理' },
  )
}

/** dismiss索引Job信息 */
function dismissIndexJob() {
  indexJobDismissed.value = true
  indexNotice.value = ''
}

onMounted(fetchIndexStatus)
</script>

<template>
  <div class="index-page">
    <header class="index-head">
      <div>
        <p class="eyebrow">管理 · 索引</p>
        <h1>索引管理</h1>
        <p class="page-subtitle">查看公开索引标记、Chroma 实际向量与待处理异常</p>
      </div>
      <div class="index-actions">
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          :disabled="indexBusy"
          @click="fetchIndexStatus()"
        >
          <AppIcon name="refresh-cw" :size="13" /> 刷新状态
        </button>
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          :disabled="indexBusy || !indexStatus?.summary?.orphan_vectors"
          @click="confirmCleanOrphans"
        >
          清理孤儿向量
        </button>
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          :disabled="indexBusy"
          @click="confirmRebuildAll(false)"
        >
          重建全部（不含特藏）
        </button>
        <button
          class="btn btn-danger btn-sm"
          type="button"
          :disabled="indexBusy"
          @click="confirmRebuildAll(true)"
        >
          重建全部（含特藏）
        </button>
      </div>
    </header>

    <!-- 重建任务的统一耗时状态（TaskStatus 只在运行中显示）；终态与进度仍由下方任务卡与提示行承载 -->
    <TaskStatus
      :running="indexJob?.status === 'running'"
      status-label="索引任务进行中"
      :elapsed="indexJobElapsed"
    />

    <p v-if="indexError" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ indexError }}</span>
      </span>
    </p>
    <p v-if="indexNotice" class="notice-banner success" role="status">
      <span class="banner-text">
        <AppIcon name="check-circle" :size="15" />
        <span>{{ indexNotice }}</span>
      </span>
    </p>

    <div v-if="indexLoading" class="status-msg">正在扫描索引状态…</div>

    <div v-if="indexJob" class="index-job" :class="`job-${indexJob.status}`">
      <div class="job-head">
        <strong>
          {{
            indexJob.status === 'running'
              ? '索引任务进行中'
              : indexJob.status === 'failed'
                ? '索引任务失败'
                : '索引任务完成'
          }}
        </strong>
        <span class="muted small"
          >{{ indexJob.phase }} · {{ formatNumber(indexJob.done) }} / {{ formatNumber(indexJob.total) }}</span
        >
        <button
          v-if="indexJob.status !== 'running'"
          class="btn btn-ghost btn-sm"
          type="button"
          @click="dismissIndexJob"
        >
          关闭
        </button>
      </div>
      <div
        class="job-progress"
        role="progressbar"
        :aria-valuenow="indexPercent"
        aria-valuemin="0"
        aria-valuemax="100"
      >
        <i :style="{ width: `${indexPercent}%` }"></i>
      </div>
      <p v-if="indexJob.current" class="muted small">{{ indexJob.current }}</p>
      <p v-if="indexJob.error" class="index-error-text">{{ indexJob.error }}</p>
      <ul v-if="indexJob.results?.length" class="job-results">
        <li v-for="result in indexJob.results" :key="result.key">
          <strong>{{ result.label }}</strong>
          <span>已索引 {{ formatNumber(result.indexed) }} / {{ formatNumber(result.total) }}</span>
          <span v-if="result.errors" class="index-error-text">{{ result.errors }} 条失败</span>
        </li>
      </ul>
      <p v-if="indexJob.status === 'running'" class="muted small">
        任务在后台运行，可以离开本页；返回索引管理后会继续显示进度。
      </p>
    </div>

    <template v-if="indexStatus">
      <section class="index-summary" aria-label="公开索引总览">
        <div>
          <span class="value">{{ formatNumber(indexOverview.entries) }}</span
          ><span class="label">公开索引条目</span>
        </div>
        <div>
          <span class="value">{{ formatNumber(indexOverview.indexed) }}</span
          ><span class="label">已索引</span>
        </div>
        <div>
          <span class="value">{{ formatNumber(indexOverview.unindexed) }}</span
          ><span class="label">未索引</span>
        </div>
        <div>
          <span class="value">{{ formatNumber(indexOverview.vectors) }}</span
          ><span class="label">公开向量</span>
        </div>
        <div>
          <span class="value">{{ formatNumber(indexOverview.archived) }}</span
          ><span class="label">归档特藏条目</span>
        </div>
        <div>
          <span class="value" :class="{ warning: indexOverview.pending }">{{
            formatNumber(indexOverview.pending)
          }}</span
          ><span class="label">待处理</span>
        </div>
      </section>

      <div class="index-charts">
        <section class="index-chart-card">
          <h2>公开索引覆盖</h2>
          <p class="chart-caption">
            {{ formatNumber(indexOverview.entries) }} 条公开条目，{{ formatNumber(indexOverview.indexed) }}
            条已索引
          </p>
          <ChartPanel
            :option="indexCoverageOption"
            height="260px"
            label="知识库、规章制度与公开特藏的索引覆盖率"
          />
        </section>
        <section class="index-chart-card">
          <h2>公开向量分布</h2>
          <p class="chart-caption">
            {{ formatNumber(indexOverview.vectors) }} 个公开向量；
            {{ formatNumber(indexOverview.archivedVectors) }} 个归档向量
          </p>
          <ChartPanel
            :option="indexDistributionOption"
            height="260px"
            label="知识库、规章制度与公开特藏的向量数量分布"
          />
        </section>
      </div>

      <div class="index-grid">
        <article
          v-for="item in indexStatus.collections"
          :key="item.key"
          class="index-card"
          :class="{ 'index-card--special': item.key === 'special_collections' }"
        >
          <header class="index-card-head">
            <div>
              <h2>{{ item.label }}</h2>
              <p class="muted small">{{ item.description }}</p>
            </div>
            <span class="badge" :class="indexHealthBadge[item.health]">{{ item.health_label }}</span>
          </header>
          <dl class="index-metrics">
            <div>
              <dt>数据库条目</dt>
              <dd>{{ formatNumber(item.total) }}</dd>
            </div>
            <div>
              <dt>SQL 已索引</dt>
              <dd>{{ formatNumber(item.indexed) }}</dd>
            </div>
            <div>
              <dt>Chroma 向量</dt>
              <dd>{{ formatNumber(item.vector_count) }}</dd>
            </div>
            <div>
              <dt>孤儿向量</dt>
              <dd :class="{ warning: item.orphan_vectors }">{{ formatNumber(item.orphan_vectors) }}</dd>
            </div>
            <div>
              <dt>缺失条目</dt>
              <dd :class="{ warning: item.missing_entries }">{{ formatNumber(item.missing_entries) }}</dd>
            </div>
            <div>
              <dt>空内容</dt>
              <dd>{{ formatNumber(item.empty_entries) }}</dd>
            </div>
          </dl>
          <div v-if="item.key === 'special_collections'" class="index-special-split">
            <div>
              <span>公开特藏</span>
              <strong>{{ formatNumber(item.public || 0) }} 条</strong>
              <em>{{ formatNumber(item.public_vectors || 0) }} 个向量</em>
            </div>
            <div>
              <span>归档特藏</span>
              <strong>{{ formatNumber(item.archived || 0) }} 条</strong>
              <em>{{ formatNumber(item.archived_vectors || 0) }} 个向量</em>
            </div>
          </div>
          <p v-if="item.note" class="muted small">{{ item.note }}</p>
          <p v-if="item.error" class="index-error-text">{{ item.error }}</p>
          <p v-if="item.orphan_entry_sample?.length" class="muted small">
            孤儿示例：{{ item.orphan_entry_sample.join('、') }}
          </p>
          <p v-if="item.missing_entry_sample?.length" class="muted small">
            缺失示例：{{ item.missing_entry_sample.join('、') }}
          </p>
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            :disabled="indexBusy"
            @click="confirmRebuild(item.key)"
          >
            重建此索引
          </button>
        </article>
      </div>
      <p class="muted small">状态扫描于 {{ formatDateTime(indexStatus.generated_at) }}</p>
    </template>

    <ConfirmDialog
      :show="!!confirmDialog"
      :title="confirmDialog?.title || '确认操作'"
      :message="confirmDialog?.message || ''"
      :error="confirmError"
      :busy="confirmBusy"
      :tone="confirmDialog?.tone || 'neutral'"
      :confirm-label="confirmDialog?.confirmLabel || '确认'"
      @confirm="runConfirm"
      @cancel="confirmDialog = null"
    />
  </div>
</template>

<style scoped>
.index-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.index-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.index-head h1 {
  margin: 0 0 var(--space-2);
  color: var(--color-text);
  font-size: var(--text-display-md);
  font-weight: var(--weight-regular);
  line-height: var(--leading-tight);
  letter-spacing: 0;
}

.index-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.index-summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: var(--space-2);
}

.index-summary > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.index-summary .value {
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
}

.index-summary .label {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.index-summary .warning,
.index-metrics .warning {
  color: var(--color-warning-text);
}

.index-charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  min-width: 0;
  gap: var(--space-4);
}

.index-chart-card {
  min-width: 0;
  overflow: hidden;
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.index-chart-card h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
}

.chart-caption {
  margin: 0 0 var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.index-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}

/** 特藏体量最大、还带公开/归档拆分，独占一行；否则会把知识库与规章拉出大块空白 */
.index-card.index-card--special {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.2fr) minmax(0, 0.9fr);
  column-gap: var(--space-5);
  row-gap: var(--space-3);
  align-items: start;
}

.index-card--special .index-card-head {
  grid-column: 1;
}

.index-card--special .index-metrics {
  grid-column: 2;
  grid-row: 1;
}

.index-card--special .index-special-split {
  grid-column: 3;
  grid-row: 1;
}

.index-card--special > p,
.index-card--special > .index-error-text,
.index-card--special > .btn {
  grid-column: 1 / -1;
}

.index-card--special > .btn {
  width: 100%;
}

.index-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

/** 三张卡内容长度不同；按钮固定在底部，扫读时动作位始终对齐 */
.index-card > .btn {
  margin-top: auto;
}

.index-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.index-card-head h2 {
  margin: 0 0 2px;
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
}

/** 状态标签必须保持一行，否则长描述会把徽章压成竖排 */
.index-card-head .badge {
  flex-shrink: 0;
  white-space: nowrap;
}

.index-card-head p {
  margin: 0;
}

.index-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2) var(--space-3);
  margin: 0;
}

.index-metrics div {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.index-metrics dt {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.index-metrics dd {
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
}

.index-special-split {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}

.index-special-split > div {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
}

.index-special-split span {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.index-special-split strong {
  color: var(--color-text);
  font-size: var(--text-sm);
}

.index-special-split em {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-style: normal;
}

.index-job {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-left: 3px solid var(--color-primary);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.index-job.job-failed {
  border-left-color: var(--color-error-text);
}

.index-job.job-done {
  border-left-color: var(--color-success-text);
}

.job-head {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.job-head .btn {
  margin-left: auto;
}

.job-progress {
  height: 8px;
  overflow: hidden;
  border-radius: var(--radius-full);
  background: var(--color-inset);
}

.job-progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--color-primary-strong);
  transition: width var(--transition-fast);
}

.job-results {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--text-sm);
}

.job-results li {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.index-error-text {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-sm);
}

@media (max-width: 900px) {
  .index-charts {
    grid-template-columns: 1fr;
  }

  .index-grid {
    grid-template-columns: 1fr;
  }

  .index-card.index-card--special {
    grid-column: auto;
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .index-card--special .index-card-head,
  .index-card--special .index-metrics,
  .index-card--special .index-special-split,
  .index-card--special > p,
  .index-card--special > .index-error-text,
  .index-card--special > .btn {
    grid-column: auto;
    grid-row: auto;
  }
}

@media (max-width: 767px) {
  .index-actions {
    justify-content: flex-start;
  }
}
</style>
