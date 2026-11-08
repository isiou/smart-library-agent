<script setup>
/**
 * 同步管理：任务配置、运行记录与内容规模。
 *
 * 配置保存在数据库，后台循环每轮重新读取；页面每 8 秒静默刷新一次状态，
 * 静默刷新不会覆盖尚未保存的表单值。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as api from '../api/sync'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import ChartPanel from '../components/space/SpaceChart.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import { notify } from '../composables/useNotice'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { beijingDateKey, formatDateTime, formatNumber } from '../utils/format'
import { CHART_STATUS_COLORS } from '../utils/chartTheme'

const TASK_ICONS = {
  latest_news: 'info',
  catalog_highlights: 'bar-chart',
  official_content: 'book-open',
}
const STATUS_LABELS = {
  success: '成功',
  partial: '部分失败',
  failed: '失败',
  running: '运行中',
}
const STATUS_BADGES = {
  success: 'badge badge-success',
  partial: 'badge badge-warning',
  failed: 'badge badge-error',
  running: 'badge badge-info',
}
const POLL_MS = 8000
const RUN_PAGE_SIZE = 10

const data = ref(null)
const form = ref({})
// loading 保留页面自己的 ref：静默轮询（quiet）不碰 loading，而 guard 的
// loading 只看 pending —— 交给它会让刷新按钮与图标每 8 秒闪一次。
// 防过期（仪表盘 GET 与保存之间的竞争）交给 useAsyncGuard，error 也由它统一收口。
const loading = ref(false)
const { error, run } = useAsyncGuard('无法读取同步状态')
const saving = ref(false)
const triggering = ref('')
const runFilter = ref('')
const runLimit = ref(RUN_PAGE_SIZE)
const pendingTrigger = ref('')
const triggerError = ref('')
let pollTimer = null

const runs = computed(() => data.value?.runs || [])
const filteredRuns = computed(() =>
  runFilter.value ? runs.value.filter((item) => item.task === runFilter.value) : runs.value,
)
const visibleRuns = computed(() => filteredRuns.value.slice(0, runLimit.value))
const remainingRuns = computed(() => Math.max(filteredRuns.value.length - visibleRuns.value.length, 0))
const editableTasks = computed(() => (data.value?.tasks || []).filter((item) => item.editable))
const wechat = computed(() => data.value?.wechat || null)
const content = computed(() => data.value?.content || null)
const activeTaskCount = computed(() => (data.value?.tasks || []).filter((item) => item.active).length)
const runningCount = computed(() => {
  const taskRunning = (data.value?.tasks || []).filter((item) => item.running).length
  const wechatRunning = wechat.value?.last_run?.status === 'running' ? 1 : 0
  return taskRunning + wechatRunning
})
const runs24h = computed(() => {
  const cutoff = Date.now() - 24 * 3600 * 1000
  return runs.value.filter((item) => new Date(item.started_at).getTime() >= cutoff).length
})
const successRate = computed(() => {
  const finished = runs.value
    .filter((item) => ['success', 'partial', 'failed'].includes(item.status))
    .slice(0, 30)
  if (!finished.length) return '—'
  const ok = finished.filter((item) => item.status === 'success').length
  return `${Math.round((ok / finished.length) * 100)}%`
})
const syncedTotal = computed(() => {
  if (!content.value) return 0
  return (
    content.value.knowledge_official +
    content.value.regulations_official +
    content.value.reading_total +
    content.value.latest_news_published +
    content.value.highlights_items
  )
})
const initialSignature = ref(JSON.stringify([]))
const dirty = computed(() => formSignature() !== initialSignature.value)

function formSignature() {
  return JSON.stringify(
    editableTasks.value.map((item) => {
      const value = form.value[item.key] || {}
      return {
        task: item.key,
        enabled: Boolean(value.enabled),
        interval_hours: Number(value.interval_hours),
        months: item.key === 'official_content' ? Number(value.months) : null,
      }
    }),
  )
}

/** 间隔 1–168 小时、月数 1–120（与后端 schema 一致）；空值不能静默当成默认值。 */
const formError = computed(() => {
  for (const item of editableTasks.value) {
    const value = form.value[item.key]
    if (!value) continue
    const hours = Number(value.interval_hours)
    if (!Number.isFinite(hours) || hours < 1 || hours > 168) {
      return `「${item.label}」的间隔需为 1–168 小时`
    }
    if (item.key === 'official_content') {
      const months = Number(value.months)
      if (!Number.isFinite(months) || months < 1 || months > 120) {
        return '「官网内容」的回溯月数需为 1–120'
      }
    }
  }
  return ''
})

function resetForm() {
  const next = {}
  for (const item of editableTasks.value) {
    next[item.key] = {
      enabled: item.enabled,
      interval_hours: item.interval_hours,
      months: item.months || 1,
    }
  }
  form.value = next
  initialSignature.value = formSignature()
}

async function load({ quiet = false } = {}) {
  if (!quiet) loading.value = true
  const fresh = await run(() => api.getSyncDashboard(), { latest: true, latestKey: 'sync-dashboard' })
  if (!quiet) loading.value = false
  // undefined = 过期丢弃或失败（失败文案已进 guard 的 error ref）
  if (!fresh) return
  data.value = fresh
  // 首次加载失败后，轮询也可能先拿到数据；此时表单仍为空，必须补建。
  // 已有未保存修改时，刷新只更新状态，不覆盖用户输入。
  if (Object.keys(form.value).length === 0 || (!quiet && !dirty.value)) resetForm()
}

async function saveSettings() {
  if (saving.value) return
  if (formError.value) {
    error.value = formError.value
    return
  }
  if (editableTasks.value.some((item) => !form.value[item.key])) {
    error.value = '配置尚未加载完成，请稍后重试'
    return
  }
  // 保存开始后，任何更早发出的 GET 都不能再回写表单：占位 run 顶掉
  // sync-dashboard 的最新序号，在途 GET 的结果会被判过期丢弃。
  await run(() => Promise.resolve(null), { latest: true, latestKey: 'sync-dashboard' })
  loading.value = false
  saving.value = true
  error.value = ''
  try {
    const tasks = editableTasks.value.map((item) => {
      const value = form.value[item.key]
      return {
        task: item.key,
        enabled: Boolean(value.enabled),
        interval_hours: Number(value.interval_hours),
        months: item.key === 'official_content' ? Number(value.months) : null,
      }
    })
    const fresh = await api.updateSyncSettings(tasks)
    data.value = fresh
    resetForm()
    notify('同步配置已保存，下一轮循环或重启后生效')
  } catch (e) {
    error.value = extractErrorMessage(e, '保存同步配置失败')
  } finally {
    saving.value = false
  }
}

function requestTrigger(task) {
  triggerError.value = ''
  pendingTrigger.value = task
}

async function confirmTrigger() {
  const task = pendingTrigger.value
  if (!task) return
  triggering.value = task
  error.value = ''
  triggerError.value = ''
  try {
    await api.triggerSync(task)
    notify('已提交同步任务，运行状态会自动刷新')
    // 确认动作成功后才关闭弹窗；失败时错误留在确认框内，可直接重试。
    pendingTrigger.value = null
    await load({ quiet: true })
  } catch (e) {
    // 409 说明任务仍在跑：先刷新状态，否则按钮会保持可用、用户可以反复撞 409。
    if (e?.response?.status === 409) await load({ quiet: true })
    triggerError.value = extractErrorMessage(e, '触发同步失败')
  } finally {
    triggering.value = ''
  }
}

function showMoreRuns() {
  runLimit.value = filteredRuns.value.length
}

function resetRunLimit() {
  runLimit.value = RUN_PAGE_SIZE
}

watch(runFilter, resetRunLimit)

function summaryChips(run) {
  if (!run) return []
  const summary = run.summary || {}
  if (run.task === 'latest_news') {
    return [
      { text: `抓取 ${summary.fetched || 0}` },
      { text: `新增 ${summary.added || 0}` },
      { text: `发布 ${summary.published || 0}` },
      { text: `待审 ${summary.pending || 0}` },
    ]
  }
  if (run.task === 'catalog_highlights') {
    return [
      { text: `${summary.groups || 0} 组` },
      { text: `成功 ${summary.ok || 0}` },
      { text: `失败 ${summary.failed || 0}`, warning: Boolean(summary.failed) },
      { text: `${summary.items || 0} 条` },
    ]
  }
  if (run.task === 'official_content') {
    return [
      ['guides', '知识'],
      ['regulations', '规章'],
      ['reading', '阅读'],
    ].map(([key, label]) => {
      const item = summary[key] || {}
      const created = item.created || 0
      const updated = item.updated || 0
      return {
        text: `${label} ${created + updated}`,
        warning: Boolean(item.failed),
        title: `新增 ${created}，更新 ${updated}${item.failed ? `，失败 ${item.failed}` : ''}`,
      }
    })
  }
  if (run.task === 'wechat') {
    return [
      { text: `导入 ${summary.imported || 0}` },
      { text: `跳过 ${summary.skipped || 0}` },
      { text: `失败 ${summary.failed || 0}`, warning: Boolean(summary.failed) },
    ]
  }
  return []
}

function taskLabel(key) {
  if (key === 'wechat') return '公众号活动同步'
  return (data.value?.tasks || []).find((item) => item.key === key)?.label || key
}

function taskIcon(key) {
  return TASK_ICONS[key] || 'message-circle'
}

function taskStatus(task) {
  if (!data.value?.online_data_enabled) return { label: '在线数据已关闭', badge: 'badge' }
  if (task.running) return { label: '运行中', badge: 'badge badge-info' }
  if (!task.enabled) return { label: '已关闭', badge: 'badge' }
  const run = task.last_run
  if (!run) return { label: '等待首次运行', badge: 'badge' }
  return {
    label: STATUS_LABELS[run.status] || run.status,
    badge: STATUS_BADGES[run.status] || 'badge',
  }
}

function wechatStatus() {
  const item = wechat.value
  if (!item || item.provider === 'none' || !item.configured) {
    return { label: '未启用', badge: 'badge badge-warning' }
  }
  const run = item.last_run
  if (!run) return { label: '已配置', badge: 'badge badge-success' }
  return {
    label: STATUS_LABELS[run.status] || run.status,
    badge: STATUS_BADGES[run.status] || 'badge',
  }
}

/** 接入渠道卡片只给可执行结论，不把 .env 变量名暴露给管理员界面。 */
function wechatHint() {
  const item = wechat.value
  if (!item) return ''
  if (!data.value?.online_data_enabled) {
    return '当前为离线模式；如需公众号同步，请联系后端管理员启用'
  }
  if (item.provider === 'none' || !item.configured) {
    return '公众号活动同步未启用，请联系后端管理员启用'
  }
  return item.hint || ''
}

function triggerBusy(task) {
  return triggering.value === task
}

function canTrigger(task) {
  return Boolean(data.value?.online_data_enabled) && !triggering.value
}

function durationText(run) {
  if (!run?.duration_seconds && run?.duration_seconds !== 0) return '—'
  return `${run.duration_seconds} 秒`
}

function localDayKey(value) {
  return beijingDateKey(value)
}

const trendOption = computed(() => {
  const days = []
  const cursor = new Date(`${beijingDateKey(new Date())}T00:00:00+08:00`)
  for (let index = 13; index >= 0; index -= 1) {
    days.push(beijingDateKey(new Date(cursor.getTime() - index * 86400000)))
  }
  const series = [
    { key: 'success', name: '成功', color: CHART_STATUS_COLORS.success },
    { key: 'partial', name: '部分失败', color: CHART_STATUS_COLORS.partial },
    { key: 'failed', name: '失败', color: CHART_STATUS_COLORS.failed },
  ]
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0 },
    grid: { left: 40, right: 16, top: 40, bottom: 28 },
    xAxis: { type: 'category', data: days.map((day) => day.slice(5)) },
    yAxis: { type: 'value', minInterval: 1 },
    series: series.map((item) => ({
      name: item.name,
      type: 'bar',
      stack: 'total',
      barMaxWidth: 26,
      itemStyle: { color: item.color },
      data: days.map(
        (day) =>
          runs.value.filter((run) => run.status === item.key && localDayKey(run.started_at) === day).length,
      ),
    })),
  }
})

const statusOption = computed(() => {
  const keys = ['success', 'partial', 'failed', 'running']
  const colors = [
    CHART_STATUS_COLORS.success,
    CHART_STATUS_COLORS.partial,
    CHART_STATUS_COLORS.failed,
    CHART_STATUS_COLORS.running,
  ]
  const items = keys
    .map((key, index) => ({
      name: STATUS_LABELS[key],
      value: runs.value.slice(0, 30).filter((run) => run.status === key).length,
      itemStyle: { color: colors[index] },
    }))
    .filter((item) => item.value > 0)
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0 },
    series: [
      {
        type: 'pie',
        radius: ['46%', '70%'],
        center: ['50%', '44%'],
        label: { formatter: '{b} {c}' },
        data: items,
      },
    ],
  }
})

const contentOption = computed(() => {
  const counts = content.value
  if (!counts) return {}
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 96, right: 24, top: 16, bottom: 24 },
    xAxis: { type: 'value' },
    yAxis: {
      type: 'category',
      data: ['知识库官网', '官网规章', '阅读活动官网', '阅读活动微信', '已发布消息', '热门快照'],
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { color: CHART_STATUS_COLORS.running, borderRadius: [0, 4, 4, 0] },
        data: [
          counts.knowledge_official,
          counts.regulations_official,
          counts.reading_official,
          counts.reading_external,
          counts.latest_news_published,
          counts.highlights_items,
        ],
      },
    ],
  }
})

function warnBeforeUnload(event) {
  if (!dirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

onMounted(() => {
  load()
  pollTimer = window.setInterval(() => {
    if (!document.hidden) load({ quiet: true })
  }, POLL_MS)
  window.addEventListener('beforeunload', warnBeforeUnload)
})

onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
  window.removeEventListener('beforeunload', warnBeforeUnload)
  pollTimer = null
})
</script>

<template>
  <div class="sync-page">
    <header class="sync-head">
      <div>
        <p class="eyebrow">管理 · 同步</p>
        <div class="title-row">
          <h1>同步管理</h1>
          <span v-if="data?.online_data_enabled" class="mode-pill">
            <AppIcon name="check-circle" :size="12" />
            在线数据已开启
          </span>
        </div>
        <p class="page-subtitle">管理官网、OPAC 与公众号的同步任务、配置与运行记录</p>
      </div>
      <div class="head-actions">
        <span v-if="dirty" class="unsaved-text">有未保存修改</span>
        <button class="btn btn-secondary" type="button" :disabled="loading || saving" @click="load()">
          <AppIcon name="refresh-cw" :size="14" :class="{ spinning: loading }" />
          刷新
        </button>
        <button
          class="btn"
          :class="{ 'btn-secondary': !dirty }"
          type="button"
          :disabled="!dirty || saving || !!formError"
          @click="saveSettings"
        >
          <AppIcon name="check-circle" :size="14" />
          {{ saving ? '保存中…' : '保存配置' }}
        </button>
      </div>
    </header>

    <div v-if="data && !data.online_data_enabled" class="mode-banner" role="status">
      <AppIcon name="alert-circle" :size="16" />
      <span>在线数据模式未启用，同步任务不会运行。请联系后端管理员启用后重启服务。</span>
    </div>

    <p v-if="formError" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ formError }}</span>
      </span>
    </p>

    <div v-if="error" class="sync-toast-stack">
      <div class="sync-toast error" role="alert">
        <span class="toast-text">
          <AppIcon name="info" :size="16" />
          <span>{{ error }}</span>
        </span>
        <div class="toast-actions">
          <button class="btn btn-secondary btn-sm" type="button" @click="load()">重试</button>
          <button class="toast-close" type="button" aria-label="关闭提示" @click="error = ''">
            <AppIcon name="x" :size="16" />
          </button>
        </div>
      </div>
    </div>

    <div v-if="loading && !data" class="status-msg" role="status">正在读取同步状态…</div>

    <template v-else-if="data">
      <section class="stat-strip" aria-label="同步概览">
        <div class="item">
          <span class="value">{{ activeTaskCount }}<span class="unit">/3</span></span>
          <span class="label">已启用任务</span>
        </div>
        <div class="item">
          <span class="value">{{ runningCount }}</span>
          <span class="label">运行中</span>
        </div>
        <div class="item">
          <span class="value">{{ runs24h }}</span>
          <span class="label">近 24 小时运行</span>
        </div>
        <div class="item">
          <span class="value">{{ successRate }}</span>
          <span class="label">近 30 次成功率</span>
        </div>
        <div class="item">
          <span class="value">{{ formatNumber(syncedTotal) }}</span>
          <span class="label">已同步内容</span>
        </div>
      </section>

      <div class="section-head">
        <div>
          <h2>定时同步</h2>
          <p>配置保存到数据库并覆盖环境变量，下一轮循环或重启生效</p>
        </div>
        <span class="muted small">共 {{ data.tasks.length }} 个任务</span>
      </div>

      <section class="sync-tasks" aria-label="定时同步任务">
        <article v-for="task in data.tasks" :key="task.key" class="panel task-card">
          <header class="task-head">
            <span class="task-icon">
              <AppIcon :name="taskIcon(task.key)" :size="18" />
            </span>
            <div class="task-title">
              <h2>{{ task.label }}</h2>
            </div>
            <span :class="taskStatus(task).badge" class="task-badge">{{ taskStatus(task).label }}</span>
          </header>
          <p class="task-desc">{{ task.description }}</p>

          <dl class="task-meta">
            <div>
              <dt>上次运行</dt>
              <dd>{{ task.last_run ? formatDateTime(task.last_run.started_at) : '尚未运行' }}</dd>
            </div>
            <div>
              <dt>下次预计</dt>
              <dd>
                {{
                  task.running
                    ? '运行中'
                    : !task.active
                      ? '任务未启用'
                      : task.next_run_at
                        ? formatDateTime(task.next_run_at)
                        : '等待首次运行'
                }}
              </dd>
            </div>
          </dl>

          <div class="task-result">
            <div v-if="task.last_run" class="task-summary">
              <div class="summary-chips">
                <span
                  v-for="chip in summaryChips(task.last_run)"
                  :key="chip.text"
                  class="summary-chip"
                  :class="{ warning: chip.warning }"
                  :title="chip.title"
                >
                  {{ chip.text }}
                </span>
              </div>
              <span class="summary-time">耗时 {{ durationText(task.last_run) }}</span>
            </div>
            <p v-else class="task-empty">尚未运行</p>
            <p v-if="task.last_run?.error" class="task-error" :title="task.last_run.error">
              {{ task.last_run.error }}
            </p>
          </div>

          <div class="task-config">
            <label class="switch-row">
              <input
                v-model="form[task.key].enabled"
                type="checkbox"
                :disabled="!data.online_data_enabled || saving"
              />
              <span class="switch-track"><span class="switch-thumb"></span></span>
              <span>启用定时同步</span>
            </label>
            <label class="field-row">
              <span>间隔</span>
              <input
                v-model.number="form[task.key].interval_hours"
                type="number"
                min="1"
                max="168"
                step="0.5"
                :disabled="!data.online_data_enabled || saving"
              />
              <span class="muted">小时</span>
            </label>
            <label v-if="task.key === 'official_content'" class="field-row">
              <span>回溯</span>
              <input
                v-model.number="form[task.key].months"
                type="number"
                min="1"
                max="120"
                step="1"
                :disabled="!data.online_data_enabled || saving"
              />
              <span class="muted">个月</span>
            </label>
          </div>

          <div class="task-actions">
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              :disabled="!canTrigger(task.key) || task.running"
              @click="requestTrigger(task.key)"
            >
              <AppIcon name="refresh-cw" :size="13" />
              {{ triggerBusy(task.key) ? '提交中…' : task.running ? '运行中…' : '立即同步' }}
            </button>
          </div>
        </article>

        <div class="section-head integration-head">
          <div>
            <h2>接入渠道</h2>
            <p>由后端管理员统一配置</p>
          </div>
        </div>

        <article v-if="wechat" class="panel task-card integration-card">
          <div class="integration-main">
            <header class="task-head">
              <span class="task-icon">
                <AppIcon name="message-circle" :size="18" />
              </span>
              <div class="task-title">
                <h2>公众号活动同步</h2>
              </div>
              <span :class="wechatStatus().badge" class="task-badge">{{ wechatStatus().label }}</span>
            </header>
            <p v-if="wechatHint()" class="task-hint">{{ wechatHint() }}</p>
          </div>
          <div class="integration-side">
            <dl class="task-meta integration-meta">
              <div>
                <dt>接入方式</dt>
                <dd>{{ wechat.provider === 'none' ? '未启用' : wechat.provider }}</dd>
              </div>
              <div>
                <dt>凭据状态</dt>
                <dd>{{ wechat.configured ? '已配置' : '未配置' }}</dd>
              </div>
              <div>
                <dt>上次运行</dt>
                <dd>{{ wechat.last_run ? formatDateTime(wechat.last_run.started_at) : '尚未运行' }}</dd>
              </div>
            </dl>
            <div v-if="wechat.last_run" class="task-summary">
              <div class="summary-chips">
                <span
                  v-for="chip in summaryChips(wechat.last_run)"
                  :key="chip.text"
                  class="summary-chip"
                  :class="{ warning: chip.warning }"
                  :title="chip.title"
                >
                  {{ chip.text }}
                </span>
              </div>
              <span class="summary-time">耗时 {{ durationText(wechat.last_run) }}</span>
            </div>
            <div class="task-actions">
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                :disabled="
                  !data.online_data_enabled ||
                  !wechat.configured ||
                  wechat.last_run?.status === 'running' ||
                  Boolean(triggering)
                "
                @click="requestTrigger('wechat')"
              >
                <AppIcon name="refresh-cw" :size="13" />
                {{ triggerBusy('wechat') ? '提交中…' : '立即同步' }}
              </button>
            </div>
          </div>
        </article>
      </section>

      <section class="chart-grid">
        <div class="panel chart-card wide">
          <header class="chart-head">
            <h2>近 14 天运行趋势</h2>
            <span class="muted small">按完成状态统计 · 数据源为最近 40 次运行</span>
          </header>
          <ChartPanel v-if="runs.length" :option="trendOption" height="280px" label="同步运行趋势" />
          <p v-else class="chart-empty">暂无运行记录</p>
        </div>
        <div class="panel chart-card">
          <header class="chart-head">
            <h2>最近运行状态</h2>
            <span class="muted small">最近 30 次</span>
          </header>
          <ChartPanel v-if="runs.length" :option="statusOption" height="260px" label="同步运行状态" />
          <p v-else class="chart-empty">暂无运行记录</p>
        </div>
        <div class="panel chart-card">
          <header class="chart-head">
            <h2>同步内容规模</h2>
            <span class="muted small">当前库内条目</span>
          </header>
          <ChartPanel v-if="content" :option="contentOption" height="260px" label="同步内容规模" />
        </div>
      </section>

      <section class="panel runs-panel">
        <header class="chart-head">
          <h2>运行记录</h2>
          <div class="runs-tools">
            <select v-model="runFilter" class="toolbar-select" aria-label="按任务筛选运行记录">
              <option value="">全部任务</option>
              <option v-for="task in data.tasks" :key="task.key" :value="task.key">
                {{ task.label }}
              </option>
              <option value="wechat">公众号活动同步</option>
            </select>
            <span class="muted small">最近 {{ filteredRuns.length }} 次</span>
          </div>
        </header>
        <div v-if="!filteredRuns.length" class="chart-empty">
          暂无运行记录
          <button v-if="runFilter" class="btn btn-secondary btn-sm" type="button" @click="runFilter = ''">
            清除筛选
          </button>
        </div>
        <div v-else class="runs-table-wrap">
          <table class="runs-table" aria-label="同步运行记录">
            <colgroup>
              <col class="col-time" />
              <col class="col-task" />
              <col class="col-trigger" />
              <col class="col-status" />
              <col class="col-duration" />
              <col />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">开始时间</th>
                <th scope="col">任务</th>
                <th scope="col">触发</th>
                <th scope="col">状态</th>
                <th scope="col">耗时</th>
                <th scope="col">结果</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in visibleRuns" :key="`${run.task}-${run.id}`">
                <td class="run-time nowrap">{{ formatDateTime(run.started_at) }}</td>
                <td>
                  <span class="run-task">
                    <span class="run-task-icon">
                      <AppIcon :name="taskIcon(run.task)" :size="14" />
                    </span>
                    <span class="run-task-label">{{ taskLabel(run.task) }}</span>
                  </span>
                </td>
                <td>
                  <span
                    class="run-trigger"
                    :class="run.trigger === 'scheduled' ? 'is-scheduled' : 'is-manual'"
                  >
                    {{ run.trigger === 'scheduled' ? '定时' : '手动' }}
                  </span>
                </td>
                <td>
                  <span class="run-status" :class="STATUS_BADGES[run.status] || 'badge'">
                    {{ STATUS_LABELS[run.status] || run.status }}
                  </span>
                </td>
                <td class="run-duration">{{ durationText(run) }}</td>
                <td class="run-result-cell">
                  <span v-if="run.error" class="run-error" :title="run.error">
                    {{ run.error }}
                  </span>
                  <span v-else class="run-summary" :title="run.summary_text || ''">
                    {{ run.summary_text || '—' }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="remainingRuns" class="runs-more">
            <button class="btn btn-secondary btn-sm" type="button" @click="showMoreRuns">
              显示更多（还有 {{ remainingRuns }} 条）
            </button>
          </div>
        </div>
      </section>
    </template>
    <ConfirmDialog
      :show="!!pendingTrigger"
      title="立即同步"
      :message="`确定立即触发「${taskLabel(pendingTrigger)}」同步？该任务会拉取并更新前台可见内容。`"
      :busy="!!triggering"
      :error="triggerError"
      @confirm="confirmTrigger"
      @cancel="pendingTrigger = null"
    />
  </div>
</template>

<style scoped>
.sync-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.sync-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-4);
}

.title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
}

.sync-head h1 {
  margin: 0;
  font-size: var(--text-display-md);
  font-weight: var(--weight-regular);
  line-height: var(--leading-tight);
}

.mode-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: var(--radius-full);
  background: var(--color-success-bg);
  color: var(--color-success-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.head-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.unsaved-text {
  color: var(--color-warning-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.sync-toast-stack {
  position: fixed;
  right: var(--space-6);
  bottom: var(--space-6);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: var(--space-3);
  max-width: min(460px, calc(100vw - 32px));
}

.sync-toast {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  width: 100%;
  padding: 12px 12px 12px 14px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--color-border);
  box-shadow: var(--shadow-overlay);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  animation: toast-in var(--duration-fast) ease-out;
}

.sync-toast.error {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.toast-text {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  min-width: 0;
}

.toast-text svg {
  flex-shrink: 0;
  margin-top: 2px;
}

.toast-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-left: auto;
  flex-shrink: 0;
}

.toast-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  margin-left: auto;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  cursor: pointer;
}

.toast-close:hover {
  background: var(--color-surface);
}

.toast-close:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

@keyframes toast-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.mode-banner {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.mode-banner svg {
  flex-shrink: 0;
  margin-top: 1px;
}

.sync-page .panel {
  margin-bottom: 0;
}

.sync-page .stat-strip {
  margin: 0;
}

.stat-strip .unit {
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  color: var(--color-text-muted);
}

.section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.section-head h2 {
  margin: 0;
  font-size: var(--text-base);
}

.section-head p {
  margin: 2px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.sync-tasks {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  grid-template-rows: repeat(6, auto);
  gap: var(--space-3);
}

.integration-head {
  grid-column: 1 / -1;
  margin-top: var(--space-2);
}

.sync-tasks .integration-card {
  grid-column: 1 / -1;
  grid-row: auto;
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(320px, 0.9fr);
  align-items: start;
  gap: var(--space-6);
}

.integration-main,
.integration-side {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.task-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.task-card:not(.integration-card) {
  display: grid;
  grid-row: span 6;
  grid-template-rows: subgrid;
}

.task-card:not(.integration-card) .task-actions {
  margin-top: 0;
}

.task-head {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.task-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-primary-text);
}

.task-title {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.task-badge {
  margin-left: auto;
  flex-shrink: 0;
}

.task-title h2 {
  margin: 0;
  font-size: var(--text-base);
}

.task-desc {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-body);
}

.task-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0;
}

.integration-meta {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.task-meta div {
  min-width: 0;
}

.task-meta dt {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.task-meta dd {
  margin: 2px 0 0;
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.task-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  min-height: 38px;
  margin: 0;
  padding: 7px 10px;
  border-left: 2px solid var(--color-border-input);
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
  color: var(--color-text);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.task-empty {
  margin: 0;
  padding: 9px 10px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.summary-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.summary-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.summary-chip.warning {
  border-color: var(--color-warning-text);
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.summary-time {
  flex-shrink: 0;
  color: var(--color-text-muted);
  white-space: nowrap;
}

.task-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  overflow-wrap: anywhere;
}

.task-hint {
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.task-config {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
}

.switch-row {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
  font-size: var(--text-sm);
}

.switch-row input {
  position: absolute;
  opacity: 0;
  width: 1px;
  height: 1px;
}

.switch-track {
  position: relative;
  width: 36px;
  height: 20px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-border-input);
  transition: background var(--transition-fast);
}

.switch-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--color-thumb);
  transition: transform var(--transition-fast);
}

.switch-row input:checked + .switch-track {
  background: var(--color-primary);
}

.switch-row input:checked + .switch-track .switch-thumb {
  transform: translateX(16px);
}

.switch-row input:focus-visible + .switch-track {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.field-row input {
  width: 86px;
  padding: 5px 8px;
  border: 1px solid var(--color-border-input);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
}

.field-row input:disabled,
.switch-row input:disabled + .switch-track {
  cursor: not-allowed;
  opacity: 0.55;
}

.task-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: auto;
}

.chart-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.chart-card.wide {
  grid-column: span 2;
}

.chart-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.chart-head h2 {
  margin: 0;
  font-size: var(--text-base);
}

.chart-empty {
  margin: 0;
  padding: var(--space-8) var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  text-align: center;
}

.runs-panel {
  min-width: 0;
}

.runs-tools {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.runs-tools .toolbar-select {
  min-width: 168px;
}

.runs-table-wrap {
  overflow: auto;
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.runs-table {
  width: 100%;
  min-width: 840px;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: var(--text-sm);
}

.runs-table .col-time {
  width: 168px;
}

.runs-table .col-task {
  width: 164px;
}

.runs-table .col-trigger {
  width: 78px;
}

.runs-table .col-status {
  width: 92px;
}

.runs-table .col-duration {
  width: 82px;
}

.runs-table th,
.runs-table td {
  padding: 11px var(--space-3);
  border-bottom: 1px solid var(--color-border-light);
  text-align: left;
  vertical-align: middle;
}

.runs-table thead th {
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
}

.runs-table tbody tr {
  transition: background var(--transition-fast);
}

.runs-table tbody tr:hover {
  background: var(--color-surface-hover);
}

.runs-table tbody tr:last-child td {
  border-bottom: 0;
}

.runs-table th:nth-child(5),
.runs-table .run-duration {
  text-align: right;
}

.run-time {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.run-task {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.run-task-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  flex: 0 0 24px;
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
}

.run-task-label {
  overflow: hidden;
  color: var(--color-text);
  font-weight: var(--weight-medium);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.run-trigger {
  display: inline-flex;
  align-items: center;
  padding: 2px var(--space-2);
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}

.run-trigger.is-scheduled {
  color: var(--color-primary-text);
}

.run-status {
  white-space: nowrap;
}

.run-duration {
  color: var(--color-text-secondary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.run-result-cell {
  min-width: 0;
}

.run-summary,
.run-error {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.run-summary {
  color: var(--color-text-secondary);
}

.run-error {
  color: var(--color-error-text);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  display: -webkit-box;
  white-space: normal;
}

.runs-more {
  display: flex;
  justify-content: center;
  padding: var(--space-3);
  border-top: 1px solid var(--color-border-light);
  background: var(--color-bg-subtle);
}

.nowrap {
  white-space: nowrap;
}

.spinning {
  animation: spin var(--duration-spin) linear infinite;
}

@media (max-width: 1100px) {
  .sync-tasks {
    grid-template-columns: 1fr;
    grid-template-rows: none;
  }

  .task-card:not(.integration-card) {
    display: flex;
    grid-row: auto;
    gap: var(--space-3);
  }

  .task-card:not(.integration-card) .task-actions {
    margin-top: auto;
  }
}

@media (max-width: 767px) {
  .sync-tasks {
    grid-template-columns: 1fr;
  }

  .sync-tasks .integration-card {
    grid-template-columns: 1fr;
    gap: var(--space-4);
  }

  .chart-grid {
    grid-template-columns: 1fr;
  }

  .chart-card.wide {
    grid-column: span 1;
  }

  .task-meta {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 560px) {
  .sync-page .stat-strip > .item:last-child:nth-child(odd) {
    grid-column: span 2;
    border-left: 0;
  }

  .sync-toast {
    right: var(--space-4);
    bottom: var(--space-4);
    left: var(--space-4);
    max-width: none;
  }
}
</style>
