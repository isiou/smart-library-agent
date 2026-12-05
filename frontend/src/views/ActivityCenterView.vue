<script setup>
/** 活动中心 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import * as api from '../api/activities'
import * as syncApi from '../api/sync'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import AppSkeleton from '../components/common/AppSkeleton.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import ModalShell from '../components/common/ModalShell.vue'
import PagerBar from '../components/common/PagerBar.vue'
import TaskStatus from '../components/common/TaskStatus.vue'
import ReadingActivitiesPanel from '../components/activities/ReadingActivitiesPanel.vue'
import { notify } from '../composables/useNotice'
import { useBackgroundTask } from '../composables/useBackgroundTask'
import { useAuthStore } from '../stores/auth'
import { activityStatusLabel, refineStatusLabel, sourceLabel } from '../utils/displayLabels'
import { formatDate, formatDateTime } from '../utils/format'
import { isImeEnter } from '../utils/keyboard'
import { scrollBehavior } from '../utils/motion'
import { safeExternalUrl } from '../utils/url'

const PAGE_SIZE = 20
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')
const TABS = [
  { key: 'activities', label: '排期活动' },
  { key: 'reading', label: '阅读活动档案' },
]
// 阅读档案对游客可见，排期活动要求登录
const initialTab =
  route.query.tab === 'activities'
    ? 'activities'
    : route.query.tab === 'reading'
      ? 'reading'
      : auth.isAuthenticated
        ? 'activities'
        : 'reading'
const activeTab = ref(initialTab)
const readingPanelRef = ref(null)
const officialSyncing = ref(false)
// 页面横幅里的「重试」要回到失败的那个动作，而不是一律重拉列表
const errorAction = ref(null)

/** 清空错误信息 */
function clearError() {
  error.value = ''
  errorAction.value = null
}

/**
 * switch标签页信息
 *
 * @param tab 参数值
 */
function switchTab(tab) {
  if (!TABS.some((item) => item.key === tab) || activeTab.value === tab) return
  activeTab.value = tab
  detail.value = null
  showEditor.value = false
  clearError()
  const query = { ...route.query }
  if (tab === 'reading') query.tab = 'reading'
  else delete query.tab
  router.replace({ name: 'activities', query })
  // 切视图是页面级动作，回到页首；查询串本身的变化不触发滚动
  window.scrollTo({ top: 0, behavior: scrollBehavior() })
  if (tab === 'activities') load()
}

watch(
  () => route.query.tab,
  (value) => {
    if (route.name !== 'activities') return
    const next = value === 'reading' ? 'reading' : 'activities'
    if (next === activeTab.value) return
    activeTab.value = next
    detail.value = null
    clearError()
    if (next === 'activities') load()
  },
)

const items = ref([])
const stats = ref({})
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const error = ref('')

const summaryStats = computed(() => {
  const s = stats.value || {}
  if (!s.total) return []
  if (isAdmin.value) {
    return [
      { label: '全部活动', value: s.total },
      { label: '已发布', value: s.published || 0 },
      { label: '即将开始', value: s.upcoming || 0 },
      { label: '待核对草稿', value: s.drafts || 0, warning: (s.drafts || 0) > 0 },
    ]
  }
  return [
    { label: '已发布', value: s.published || 0 },
    { label: '即将开始', value: s.upcoming || 0 },
  ]
})

const filters = reactive({ when: 'upcoming', kind: '', q: '' })
const KINDS = ['讲座', '展览', '读书会', '培训', '竞赛', '其他']
const WHEN_TABS = [
  { value: 'upcoming', label: '即将开始' },
  { value: 'ongoing', label: '进行中' },
  { value: 'past', label: '往期' },
  { value: '', label: '全部' },
]

// 详情
const detail = ref(null)
// 详情正文单独拉取（列表条目已瘦身不带 content）
const detailLoading = ref(false)
const detailError = ref('')
let detailSeq = 0
let refineSeq = 0

// 编辑
const showEditor = ref(false)
const editing = ref(null)
// 打开编辑器时的表单快照，用于判断「有没有未保存的修改」
const editorSnapshot = ref('')
const saving = ref(false)
const editorError = ref('')
const blankForm = () => ({
  title: '',
  summary: '',
  content: '',
  start_at: '',
  end_at: '',
  location: '',
  organizer: '',
  kind: '讲座',
  registration_url: '',
  status: 'published',
})
const form = reactive(blankForm())

// 同步
const showSync = ref(false)
const syncMode = ref('urls')
const urlText = ref('')
const syncResult = ref(null)
const syncing = ref(false)
const syncError = ref('')
const wechatStatus = ref(null)
const syncForm = reactive({ account: '', limit: 10 })

// 自动整理
const refining = ref(false)
const refineTask = useBackgroundTask()
const importTask = useBackgroundTask()
const { elapsed: refineTaskElapsed, statusLabel: refineTaskStatusLabel } = refineTask

// 删除确认（`ConfirmDialog` 而不是 `window.confirm`：后者不可样式化，且体验与其余确认框不一致）
const pendingRemove = ref(null)
const removing = ref(false)
const removeError = ref('')

// 编辑器有未保存修改时的放弃确认
const confirmDiscard = ref(false)

/** 哪些字段的原文依据没通过校验 —— 这些要重点核对 */
function unverifiedFields(item) {
  const verified = item.field_verified
  if (!verified) return []
  return Object.entries(verified)
    .filter(([, ok]) => !ok)
    .map(([field]) => FIELD_LABEL[field] || field)
}

const FIELD_LABEL = {
  start_at: '开始时间',
  end_at: '结束时间',
  location: '地点',
  organizer: '主办方',
}

/** evidence信息 */
function evidenceOf(item, field) {
  return (item.field_evidence || {})[field] || ''
}

/** confidence信息 */
function confidenceOf(item, field) {
  return (item.field_confidence || {})[field] || ''
}

/** confidenceLabel信息 */
function confidenceLabel(level) {
  return { high: '明确', medium: '一般', low: '不足' }[level] || level
}

/**
 * refineOne信息
 *
 * @param item 参数值
 */
async function refineOne(item) {
  // 与详情正文加载用各自的序号：共用 `detailSeq` 时，整理流程一推进序号， `openDetail` 的 finally 就永远等不到复位，正文区会卡在「正在载入正文…」
  const ticket = ++refineSeq
  refining.value = true
  detailError.value = ''
  try {
    const res = await api.refineActivity(item.id)
    notify(res.status === 'done' ? '自动整理完成' : `自动整理未完成：${res.reason || res.status}`)
    // 重新拉取，让详情里显示整理后的字段与原文摘录
    const fresh = await api.getActivity(item.id)
    if (ticket === refineSeq && detail.value?.id === item.id) detail.value = fresh
    await load()
  } catch (err) {
    detailError.value = extractErrorMessage(err, '自动整理失败')
  } finally {
    refining.value = false
  }
}

/**
 * refinePending信息
 */
async function refinePending() {
  refining.value = true
  clearError()
  try {
    await refineTask.start(() => api.refineActivities({}), {
      onDone: async (res) => {
        notify(
          `自动整理：完成 ${res?.done ?? 0} 条，失败 ${res?.failed ?? 0} 条，跳过 ${res?.skipped ?? 0} 条`,
        )
        await load()
      },
      onError: (err) => {
        error.value = extractErrorMessage(err, '批量整理失败')
        errorAction.value = refinePending
      },
    })
  } finally {
    refining.value = false
  }
}

/** 详情与列表的空值时间：截到分钟；缺失时沿用活动页的「时间待定」 */
function fmt(dt) {
  return dt ? formatDateTime(dt) : '时间待定'
}

/** 卡片日块：返回 YYYY-MM-DD，模板再取后两位显示日 */
function dayOf(dt) {
  return formatDate(dt)
}

/** month信息 */
function monthOf(dt) {
  if (!dt) return '—'
  const m = String(dt).slice(5, 7)
  return `${Number(m)}月`
}

/** whenLabel信息 */
function whenLabel(item) {
  if (!item.start_at) return '时间待定'
  const now = Date.now()
  const start = new Date(item.start_at).getTime()
  const end = item.end_at ? new Date(item.end_at).getTime() : start + 86400000
  if (start > now) return '即将开始'
  if (end < now) return '已结束'
  return '进行中'
}

let loadSeq = 0

/**
 * 加载信息
 */
async function load() {
  if (!auth.isAuthenticated) return
  const ticket = ++loadSeq
  loading.value = true
  clearError()
  try {
    const data = await api.listActivities({
      when: filters.when,
      kind: filters.kind,
      q: filters.q,
      includeUnpublished: isAdmin.value,
      page: page.value,
      size: PAGE_SIZE,
    })
    if (ticket !== loadSeq) return
    items.value = data.items
    total.value = data.total
    stats.value = data.stats || {}
  } catch (err) {
    if (ticket === loadSeq) {
      error.value = extractErrorMessage(err, '加载活动失败')
      errorAction.value = load
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

/** change页码信息 */
function changePage(next) {
  page.value = next
  load()
}

/** 筛选条件变化一律回到第 1 页，否则会停在旧条件下的页码上 */
function resetAndLoad() {
  page.value = 1
  load()
}

/** 清空Filters信息 */
function clearFilters() {
  filters.when = 'upcoming'
  filters.kind = ''
  filters.q = ''
  page.value = 1
  load()
}

/** 打开详情
 * @param item 参数值
 */
async function openDetail(item) {
  const ticket = ++detailSeq
  detail.value = item
  detailLoading.value = true
  detailError.value = ''
  try {
    const fresh = await api.getActivity(item.id)
    // 用户可能在请求返回前关掉了详情或打开了另一条：不要把它重新弹出来
    if (ticket === detailSeq && detail.value?.id === item.id) detail.value = fresh
  } catch (err) {
    if (ticket === detailSeq && detail.value?.id === item.id) {
      detailError.value = extractErrorMessage(err, '正文加载失败，请重试')
    }
  } finally {
    if (ticket === detailSeq) detailLoading.value = false
  }
}

/** 关闭Detail信息 */
function closeDetail() {
  detail.value = null
  detailError.value = ''
}

/** 输入法选字时的 Enter 只上屏，不触发搜索 */
function onSearchEnter(event) {
  if (isImeEnter(event)) return
  resetAndLoad()
}

/** 切换时间筛选 */
function switchWhen(value) {
  filters.when = value
  resetAndLoad()
}

/** 从详情切到编辑：先关详情再开编辑 */
function editFromDetail(item) {
  detail.value = null
  openEditor(item)
}

/**
 * 打开Editor信息
 *
 * @param item 参数值
 */
function openEditor(item) {
  editing.value = item || null
  editorError.value = ''
  Object.assign(form, blankForm())
  if (item) {
    Object.assign(form, {
      title: item.title || '',
      summary: item.summary || '',
      content: item.content || '',
      // datetime-local 需要 'YYYY-MM-DDTHH:mm'
      start_at: item.start_at ? String(item.start_at).slice(0, 16) : '',
      end_at: item.end_at ? String(item.end_at).slice(0, 16) : '',
      location: item.location || '',
      organizer: item.organizer || '',
      kind: item.kind || '讲座',
      registration_url: item.registration_url || '',
      status: item.status || 'published',
    })
  }
  // 快照必须在填充之后取：Esc 只允许关掉没有改动过的表单
  editorSnapshot.value = JSON.stringify(form)
  showEditor.value = true
}

/**
 * 保存信息
 */
async function save() {
  if (!form.title.trim()) {
    editorError.value = '标题不能为空'
    return
  }
  if (form.start_at && form.end_at && form.end_at < form.start_at) {
    editorError.value = '结束时间不能早于开始时间'
    return
  }
  if (form.registration_url && !safeExternalUrl(form.registration_url)) {
    editorError.value = '报名链接必须是 http:// 或 https:// 开头的完整地址'
    return
  }
  saving.value = true
  editorError.value = ''
  try {
    const payload = { ...form }
    // 空字符串会被后端当作有效值；时间字段留空要显式传 null
    for (const key of ['start_at', 'end_at']) {
      payload[key] = payload[key] ? payload[key] : null
    }
    if (editing.value) {
      await api.updateActivity(editing.value.id, payload)
      notify('已保存')
    } else {
      await api.createActivity(payload)
      notify('已新增活动')
    }
    showEditor.value = false
    await load()
  } catch (err) {
    editorError.value = extractErrorMessage(err, '保存失败')
  } finally {
    saving.value = false
  }
}

/** 移除信息 */
async function remove(item) {
  pendingRemove.value = item
  removeError.value = ''
}

/**
 * do移除信息
 */
async function doRemove() {
  const item = pendingRemove.value
  if (!item) return
  removing.value = true
  try {
    await api.deleteActivity(item.id)
    notify('已删除')
    detail.value = null
    pendingRemove.value = null
    await load()
    // 删掉当前页最后一条时页码会越界，退回上一页而不是停在空列表
    if (!items.value.length && page.value > 1) {
      page.value -= 1
      await load()
    }
  } catch (err) {
    // 报在确认框内部：页面横幅会被弹窗遮罩挡住，确认框留着可直接重试
    removeError.value = extractErrorMessage(err, '删除失败')
  } finally {
    removing.value = false
  }
}

/**
 * publish信息
 *
 * @param item 参数值
 */
async function publish(item) {
  detailError.value = ''
  try {
    await api.updateActivity(item.id, { status: 'published' })
    notify('已发布')
    detail.value = null
    await load()
  } catch (err) {
    // 详情弹窗还开着，错误必须留在弹窗里；页面横幅会被遮罩挡住
    detailError.value = extractErrorMessage(err, '发布失败')
  }
}

/**
 * 打开同步信息
 */
async function openSync() {
  showSync.value = true
  syncResult.value = null
  syncError.value = ''
  if (!wechatStatus.value) {
    try {
      wechatStatus.value = await api.getWechatStatus()
    } catch {
      wechatStatus.value = null
    }
  }
}

/**
 * 运行Import信息
 */
async function runImport() {
  const urls = urlText.value
    .split(/[\n\s,，]+/)
    .map((u) => u.trim())
    .filter(Boolean)
  if (!urls.length) {
    syncError.value = '请至少粘贴一个链接'
    return
  }
  syncing.value = true
  syncError.value = ''
  syncResult.value = null
  try {
    await importTask.start(() => api.importActivityUrls(urls), {
      onDone: async (result) => {
        syncResult.value = result
        await load()
      },
      onError: (err) => {
        syncError.value = extractErrorMessage(err, '导入失败')
      },
    })
  } finally {
    syncing.value = false
  }
}

/**
 * 运行Wechat同步信息
 */
async function runWechatSync() {
  syncing.value = true
  syncError.value = ''
  syncResult.value = null
  try {
    syncResult.value = await api.syncWechatActivities({ ...syncForm })
    await load()
  } catch (err) {
    syncError.value = extractErrorMessage(err, '同步失败')
  } finally {
    syncing.value = false
  }
}

/**
 * 同步OfficialContent信息
 */
async function syncOfficialContent() {
  if (!isAdmin.value || officialSyncing.value) return
  officialSyncing.value = true
  clearError()
  try {
    await syncApi.triggerSync('official_content')
    notify('已提交官网内容同步，稍后点击“刷新档案”查看新的阅读活动。')
  } catch (err) {
    error.value = extractErrorMessage(err, '提交官网内容同步失败')
    errorAction.value = syncOfficialContent
  } finally {
    officialSyncing.value = false
  }
}

/** reload阅读Panel信息 */
function reloadReadingPanel() {
  readingPanelRef.value?.reload?.()
}

/** retryCurrent信息 */
function retryCurrent() {
  const action = errorAction.value
  clearError()
  if (action) {
    action()
    return
  }
  if (activeTab.value === 'activities') load()
  else reloadReadingPanel()
}

/** go登录信息 */
function goLogin() {
  router.push({ name: 'chat', query: { login: '1', redirect: route.fullPath } })
}

/** 关闭编辑器的唯一入口（Esc / X 都经由 `ModalShell` 的 `close` 事件走到这里） */
function tryCloseEditor() {
  if (JSON.stringify(form) !== editorSnapshot.value) {
    confirmDiscard.value = true
    return
  }
  showEditor.value = false
}

/** discardEditor信息 */
function discardEditor() {
  confirmDiscard.value = false
  showEditor.value = false
}

// 换号 / 角色变化后，上一位管理员打开的草稿与详情必须立即消失；学生视角也不能 继续看到旧账号的未发布内容
watch(
  () => `${auth.user?.id || auth.user?.username || ''}:${isAdmin.value}`,
  () => {
    detail.value = null
    pendingRemove.value = null
    showEditor.value = false
    showSync.value = false
    items.value = []
    total.value = 0
    stats.value = {}
    clearError()
    if (!auth.isAuthenticated) {
      // 游客没有排期活动可看，自动落到公开的阅读档案
      activeTab.value = 'reading'
      return
    }
    page.value = 1
    if (activeTab.value === 'activities') load()
  },
)

onMounted(() => {
  if (auth.isAuthenticated && activeTab.value === 'activities') load()
})
</script>

<template>
  <div class="activity-page">
    <header class="activity-head">
      <div class="head-copy">
        <p class="eyebrow">读者活动 · 排期与档案</p>
        <h1>活动中心</h1>
        <p class="page-subtitle">讲座、展览、读书会与阅读活动档案</p>
      </div>
      <div class="head-actions">
        <template v-if="isAdmin && activeTab === 'activities'">
          <button class="btn btn-secondary" type="button" @click="openSync">
            <AppIcon name="external-link" :size="14" /> 自动同步 / 导入
          </button>
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="refining"
            title="对尚未整理的活动调用 AI 整理，可能产生调用费用"
            @click="refinePending"
          >
            <AppIcon name="refresh-cw" :size="14" />
            {{ refining ? '整理中…' : '整理待处理活动' }}
          </button>
          <button class="btn" type="button" @click="openEditor(null)">
            <AppIcon name="plus" :size="14" /> 手动录入
          </button>
        </template>
        <template v-else-if="isAdmin">
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="officialSyncing"
            @click="syncOfficialContent"
          >
            <AppIcon name="refresh-cw" :size="14" />
            {{ officialSyncing ? '提交中…' : '同步官网档案' }}
          </button>
          <button class="btn btn-secondary" type="button" @click="reloadReadingPanel">
            <AppIcon name="book-open" :size="14" /> 刷新档案
          </button>
          <router-link class="btn btn-ghost" to="/admin/sync">同步管理</router-link>
        </template>
      </div>
    </header>

    <TaskStatus
      :running="refineTask.running.value"
      :status-label="refineTaskStatusLabel"
      :elapsed="refineTaskElapsed"
    />

    <!-- 视图切换：保留 <nav> 的导航地标语义（用 role="tablist" 覆盖它反而丢掉地标）， -->
    <nav class="activity-tabs segmented" aria-label="活动中心视图">
      <button
        v-for="tab in TABS"
        :key="tab.key"
        type="button"
        :class="{ active: activeTab === tab.key }"
        :aria-pressed="activeTab === tab.key"
        @click="switchTab(tab.key)"
      >
        {{ tab.label }}
      </button>
    </nav>

    <p v-if="activeTab === 'reading'" class="muted small activity-tab-note">
      阅读活动档案为往期文章目录，活动时间、地点与报名以原文为准。
    </p>

    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
      <span class="banner-actions">
        <button class="btn btn-secondary btn-sm" type="button" @click="retryCurrent">重试</button>
        <button class="btn btn-ghost btn-sm" type="button" @click="clearError">关闭</button>
      </span>
    </div>

    <ReadingActivitiesPanel v-if="activeTab === 'reading'" ref="readingPanelRef" />

    <template v-else-if="auth.isAuthenticated">
      <div v-if="summaryStats.length" class="overview">
        <section class="stat-strip" aria-label="活动概览">
          <div v-for="s in summaryStats" :key="s.label" class="item">
            <span class="value" :class="{ warning: s.warning }">{{ s.value }}</span>
            <span class="label">{{ s.label }}</span>
          </div>
        </section>
        <p v-if="isAdmin && stats.by_source?.length" class="source-line">
          <span>来源</span>
          <span v-for="s in stats.by_source" :key="s.source" class="source-chip">
            {{ sourceLabel(s.source) || s.source }} {{ s.count }}
          </span>
        </p>
      </div>

      <div class="list-toolbar">
        <div class="segmented" role="group" aria-label="活动时间">
          <button
            v-for="t in WHEN_TABS"
            :key="t.value"
            type="button"
            :class="{ active: filters.when === t.value }"
            :aria-pressed="filters.when === t.value"
            @click="switchWhen(t.value)"
          >
            {{ t.label }}
          </button>
        </div>
        <select v-model="filters.kind" class="toolbar-select" aria-label="活动类型" @change="resetAndLoad">
          <option value="">全部类型</option>
          <option v-for="k in KINDS" :key="k" :value="k">{{ k }}</option>
        </select>
        <label class="search-field">
          <AppIcon name="search" :size="15" />
          <input
            v-model="filters.q"
            type="search"
            placeholder="搜索标题或简介"
            aria-label="搜索标题或简介"
            @keydown.enter="onSearchEnter"
          />
        </label>
        <button class="btn btn-sm" type="button" @click="resetAndLoad">搜索</button>
      </div>

      <AppSkeleton v-if="loading" :rows="3" variant="list" label="正在加载活动" />

      <div v-else-if="!items.length" class="empty">
        <span class="empty-icon">
          <AppIcon name="calendar" :size="22" />
        </span>
        <p class="empty-title">
          {{
            filters.kind || filters.q || (filters.when && filters.when !== 'upcoming')
              ? '没有符合条件的活动'
              : '暂无活动'
          }}
        </p>
        <p class="empty-hint">
          {{
            isAdmin
              ? filters.kind || filters.q
                ? '可调整筛选条件后重试'
                : '可新增活动，或从公众号文章导入'
              : filters.kind || filters.q
                ? '试试清除筛选条件'
                : '稍后再来看看'
          }}
        </p>
        <button
          v-if="filters.kind || filters.q || (filters.when && filters.when !== 'upcoming')"
          class="btn btn-secondary btn-sm"
          type="button"
          @click="clearFilters"
        >
          清除筛选
        </button>
      </div>

      <ul v-else class="list">
        <li
          v-for="item in items"
          :key="item.id"
          class="ac-card"
          role="button"
          tabindex="0"
          @click="openDetail(item)"
          @keydown.enter.prevent="openDetail(item)"
          @keydown.space.prevent="openDetail(item)"
        >
          <div class="date">
            <span class="month">{{ monthOf(item.start_at) }}</span>
            <span class="day">{{ dayOf(item.start_at).slice(8) || '—' }}</span>
          </div>
          <div class="body">
            <div class="card-head">
              <h3>{{ item.title }}</h3>
              <span class="ac-badge kind">{{ item.kind }}</span>
              <span v-if="isAdmin" class="ac-badge" :class="`s-${item.status}`">{{
                activityStatusLabel(item.status)
              }}</span>
              <span v-if="isAdmin && item.refine_status" class="ac-badge" :class="`r-${item.refine_status}`">
                {{ refineStatusLabel(item.refine_status) }}
              </span>
              <span v-if="isAdmin && unverifiedFields(item).length" class="ac-badge warn-badge">
                <AppIcon name="info" :size="11" /> {{ unverifiedFields(item).join('、') }}待核对
              </span>
            </div>
            <p class="meta">
              <span> <AppIcon name="clock" :size="12" /> {{ fmt(item.start_at) }} </span>
              <span v-if="item.location"> <AppIcon name="map-pin" :size="12" /> {{ item.location }} </span>
              <span v-if="item.organizer">{{ item.organizer }}</span>
              <span class="when">{{ whenLabel(item) }}</span>
            </p>
            <p v-if="item.summary" class="summary">{{ item.summary }}</p>
          </div>
          <span class="go" aria-hidden="true">
            <AppIcon name="arrow-left" :size="16" />
          </span>
        </li>
      </ul>

      <PagerBar :page="page" :page-size="PAGE_SIZE" :total="total" @change="changePage" />
    </template>

    <div v-else class="empty-state activity-login">
      <AppIcon name="calendar" :size="38" />
      <p>登录后查看活动中心的排期活动与报名</p>
      <span class="muted small">阅读活动档案对游客开放，可切换到上方标签查看。</span>
      <button class="btn btn-primary" type="button" @click="goLogin">登录查看</button>
    </div>

    <!-- 详情 -->
    <ModalShell v-if="detail" :show="true" :title="detail.title" @close="closeDetail">
      <div v-if="detailError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ detailError }}</span>
        </span>
        <span class="banner-actions">
          <button class="btn btn-secondary btn-sm" type="button" @click="openDetail(detail)">重试</button>
          <button class="btn btn-ghost btn-sm" type="button" @click="detailError = ''">关闭</button>
        </span>
      </div>
      <p class="meta-grid">
        <span class="k">类型</span><span>{{ detail.kind }}</span>
        <span class="k">时间</span>
        <span
          >{{ fmt(detail.start_at)
          }}<template v-if="detail.end_at"> ~ {{ fmt(detail.end_at) }}</template></span
        >
        <span class="k">地点</span><span>{{ detail.location || '未填写' }}</span> <span class="k">主办</span
        ><span>{{ detail.organizer || '未填写' }}</span>
        <span class="k">来源</span>
        <span>
          {{ sourceLabel(detail.source) || detail.source }}
          <a
            v-if="safeExternalUrl(detail.source_url)"
            :href="safeExternalUrl(detail.source_url)"
            target="_blank"
            rel="noopener noreferrer"
            >原文</a
          >
        </span>
        <span v-if="isAdmin" class="k">状态</span>
        <span v-if="isAdmin">{{ activityStatusLabel(detail.status) }}</span>
      </p>
      <div v-if="isAdmin && detail.refine_status" class="ai-block">
        <div class="ai-head">
          <strong>自动整理</strong>
          <span class="ac-badge" :class="`r-${detail.refine_status}`">
            {{ refineStatusLabel(detail.refine_status) }}
          </span>
          <span v-if="detail.refine_provider" class="muted">整理方式：{{ detail.refine_provider }}</span>
          <button class="btn btn-secondary btn-sm" :disabled="refining" @click="refineOne(detail)">
            <AppIcon name="refresh-cw" :size="12" />
            {{ refining ? '整理中…' : '重新整理' }}
          </button>
        </div>

        <p v-if="unverifiedFields(detail).length" class="warn-box">
          <AppIcon name="info" :size="14" />
          <span>
            以下字段未能在原文中核对：<strong>{{ unverifiedFields(detail).join('、') }}</strong
            >。活动已自动降级为草稿，请核对原文后再发布
          </span>
        </p>

        <div class="ev-table-wrap">
          <table class="ev-table">
            <thead>
              <tr>
                <th scope="col">字段</th>
                <th scope="col">值</th>
                <th scope="col">原文摘录</th>
                <th scope="col">核对结果</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="f in ['start_at', 'end_at', 'location', 'organizer']" :key="f">
                <td>{{ FIELD_LABEL[f] }}</td>
                <td>
                  {{ f === 'start_at' || f === 'end_at' ? fmt(detail[f]) : detail[f] || '—' }}
                </td>
                <td class="ev">
                  <span v-if="evidenceOf(detail, f)">{{ evidenceOf(detail, f) }}</span>
                  <span v-else class="muted">未找到</span>
                </td>
                <td>
                  <span v-if="confidenceOf(detail, f)" :class="`conf conf-${confidenceOf(detail, f)}`">
                    {{ confidenceLabel(confidenceOf(detail, f)) }}
                  </span>
                  <span v-else class="muted">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <p v-if="detail.refine_notes" class="ai-notes">整理说明：{{ detail.refine_notes }}</p>
        <p v-if="detail.content_raw" class="muted">
          已保留抓取原文（{{ detail.content_raw.length }} 字符），可随时核对
        </p>
      </div>

      <p v-if="detail.summary" class="summary-block">{{ detail.summary }}</p>
      <pre v-if="detail.content" class="content">{{ detail.content }}</pre>
      <p v-else-if="detailLoading" class="muted">正在载入正文…</p>
      <p v-else-if="!detailError" class="muted">这篇活动没有录入正文</p>
      <a
        v-if="safeExternalUrl(detail.registration_url)"
        class="btn btn-primary reg"
        :href="safeExternalUrl(detail.registration_url)"
        target="_blank"
        rel="noopener noreferrer"
      >
        报名 / 查看详情
      </a>
      <template v-if="isAdmin" #footer>
        <button v-if="detail.status !== 'published'" class="btn btn-primary" @click="publish(detail)">
          <AppIcon name="check-circle" :size="14" /> 发布
        </button>
        <button class="btn btn-secondary" @click="editFromDetail(detail)">
          <AppIcon name="file-text" :size="14" /> 编辑
        </button>
        <button class="btn btn-danger" @click="remove(detail)">
          <AppIcon name="trash2" :size="14" /> 删除
        </button>
      </template>
    </ModalShell>

    <!-- 编辑 -->
    <ModalShell
      v-if="showEditor"
      :show="true"
      :title="editing ? '编辑活动' : '新增活动'"
      @close="tryCloseEditor"
    >
      <div class="form">
        <label>标题 *<input v-model="form.title" class="ac-input" /></label>
        <div class="row">
          <label
            >类型
            <select v-model="form.kind" class="ac-input">
              <option v-for="k in KINDS" :key="k" :value="k">{{ k }}</option>
            </select>
          </label>
          <label
            >状态
            <select v-model="form.status" class="ac-input">
              <option value="published">已发布（学生可见）</option>
              <option value="draft">草稿（仅管理员可见）</option>
              <option value="cancelled">已取消</option>
            </select>
          </label>
        </div>
        <div class="row">
          <label>开始时间<input v-model="form.start_at" type="datetime-local" class="ac-input" /></label>
          <label>结束时间<input v-model="form.end_at" type="datetime-local" class="ac-input" /></label>
        </div>
        <div class="row">
          <label>地点<input v-model="form.location" class="ac-input" /></label>
          <label>主办方<input v-model="form.organizer" class="ac-input" /></label>
        </div>
        <label
          >报名链接<input v-model="form.registration_url" class="ac-input" placeholder="https://"
        /></label>
        <label>简介<textarea v-model="form.summary" class="ac-input" rows="2" /></label>
        <label>正文<textarea v-model="form.content" class="ac-input" rows="7" /></label>
        <p v-if="editorError" class="notice-banner error" role="alert">
          <span class="banner-text">
            <AppIcon name="info" :size="15" />
            <span>{{ editorError }}</span>
          </span>
        </p>
      </div>
      <template #footer>
        <button class="btn btn-primary" :disabled="saving" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
        <button class="btn btn-secondary" @click="showEditor = false">取消</button>
      </template>
    </ModalShell>

    <!-- 同步 -->
    <ModalShell v-if="showSync" :show="true" title="同步公众号活动" @close="showSync = false">
      <div class="form">
        <div class="segmented dialog-segmented" role="group" aria-label="同步方式">
          <button
            type="button"
            :class="{ active: syncMode === 'urls' }"
            :aria-pressed="syncMode === 'urls'"
            @click="syncMode = 'urls'"
          >
            批量导入链接
          </button>
          <button
            type="button"
            :class="{ active: syncMode === 'api' }"
            :aria-pressed="syncMode === 'api'"
            @click="syncMode = 'api'"
          >
            公众号自动同步
          </button>
        </div>

        <template v-if="syncMode === 'urls'">
          <p class="hint">每行一个公众号文章链接，无需额外凭据</p>
          <textarea
            v-model="urlText"
            class="ac-input mono"
            rows="7"
            placeholder="https://mp.weixin.qq.com/s/...&#10;https://mp.weixin.qq.com/s/..."
          />
          <p class="hint muted">
            导入后先进入<strong>草稿</strong>，自动识别的时间与地点需核对后发布，重复链接会自动跳过
          </p>
          <button class="btn btn-primary" :disabled="syncing" @click="runImport">
            {{ syncing ? '导入中…' : '开始导入' }}
          </button>
        </template>

        <template v-else>
          <p v-if="wechatStatus && !wechatStatus.configured" class="warn-box">
            {{ wechatStatus.hint }}
          </p>
          <p v-else-if="wechatStatus" class="hint">
            已配置微信公众号 API（provider: {{ wechatStatus.provider }}）。
          </p>
          <label>公众号账号（可选）<input v-model="syncForm.account" class="ac-input" /></label>
          <label
            >最多拉取条数<input
              v-model.number="syncForm.limit"
              type="number"
              min="1"
              max="50"
              class="ac-input"
          /></label>
          <button
            class="btn btn-primary"
            :disabled="syncing || (wechatStatus && !wechatStatus.configured)"
            @click="runWechatSync"
          >
            {{ syncing ? '同步中…' : '开始同步' }}
          </button>
        </template>

        <p v-if="syncError" class="error" role="alert">{{ syncError }}</p>

        <div v-if="syncResult" class="result">
          <p>
            成功 {{ syncResult.imported.length }} · 跳过 {{ syncResult.skipped.length }} · 失败
            {{ syncResult.failed.length }}
          </p>
          <ul v-if="syncResult.imported.length">
            <li v-for="r in syncResult.imported" :key="r.id">
              {{ r.title }}
              <span v-if="r.needs_review && r.needs_review.length" class="warn">
                （待补：{{ r.needs_review.join('、') }}）
              </span>
            </li>
          </ul>
          <ul v-if="syncResult.failed.length">
            <li v-for="(r, i) in syncResult.failed" :key="i">{{ r.url }}：{{ r.reason }}</li>
          </ul>
        </div>
      </div>
    </ModalShell>

    <!-- 删除确认：叠加在详情弹窗之上，BaseModal 的栈保证 Esc 只归最上层管 -->
    <ConfirmDialog
      :show="!!pendingRemove"
      title="删除活动"
      :message="`确定删除「${pendingRemove?.title || ''}」？删除后不可恢复。`"
      :error="removeError"
      :busy="removing"
      tone="danger"
      confirm-label="删除"
      @confirm="doRemove"
      @cancel="pendingRemove = null"
    />

    <!-- 放弃未保存的编辑 -->
    <ConfirmDialog
      :show="confirmDiscard"
      title="放弃修改"
      message="编辑器里有未保存的修改，关闭后将丢失。确定放弃吗？"
      tone="danger"
      confirm-label="放弃修改"
      @confirm="discardEditor"
      @cancel="confirmDiscard = false"
    />
  </div>
</template>

<style scoped>
.activity-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.activity-tabs {
  align-self: flex-start;
}

.activity-tab-note {
  margin: calc(var(--space-2) * -1) 0 0;
}

/** 页头 */
.activity-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-copy {
  min-width: 0;
}

.activity-head h1 {
  margin: 0 0 var(--space-2);
  font-size: var(--text-display-md);
  font-weight: var(--weight-regular);
  line-height: var(--leading-tight);
}

.head-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

/** 概览与来源 */
.overview {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.source-line {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.source-chip {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-12) var(--space-3);
  text-align: center;
}

.empty-icon {
  display: inline-grid;
  place-items: center;
  width: 44px;
  height: 44px;
  margin-bottom: 2px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-primary-text);
}

.empty-title {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.empty-hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

/** 活动列表 */
.list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ac-card {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  padding: var(--space-4);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
  cursor: pointer;
  transition: background var(--transition-fast);
}

.ac-card:hover {
  background: var(--color-primary-light);
}

.ac-card:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  background: var(--color-primary-light);
}

.date {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 56px;
  min-height: 56px;
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.date .month {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.date .day {
  color: var(--color-primary-text);
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
  line-height: 1.1;
}

.body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.card-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.card-head h3 {
  margin: 0;
  font-size: var(--text-base);
  line-height: 1.4;
}

/** 活动状态与 AI 整理状态的小胶囊 */
.ac-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  white-space: nowrap;
}

.ac-badge.kind {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.ac-badge.s-draft {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.ac-badge.s-cancelled {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.ac-badge.r-pending {
  color: var(--color-text-muted);
}

.ac-badge.r-running {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.ac-badge.r-done {
  background: var(--color-success-bg);
  color: var(--color-success-text);
}

.ac-badge.r-failed,
.ac-badge.warn-badge {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.meta span {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}

.meta .when {
  color: var(--color-primary-text);
  font-weight: var(--weight-medium);
}

.summary {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-body);
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.go {
  align-self: center;
  flex-shrink: 0;
  color: var(--color-text-muted);
  opacity: 0;
  transform: rotate(180deg);
  transition: opacity var(--transition-fast);
}

.ac-card:hover .go {
  opacity: 1;
}

/** 表单控件：本页弹窗里的输入比共享表单小一号 */
.ac-input {
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  font-size: var(--text-sm);
  background: var(--color-surface);
  color: var(--color-text);
}

.mono {
  font-family: var(--font-mono);
}

/** AI 整理详情 */
.ai-block {
  margin-bottom: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
}

.ai-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
  font-size: var(--text-sm);
}

.ai-head .muted {
  font-size: var(--text-xs);
}

.ev-table-wrap {
  overflow-x: auto;
}

.ev-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-xs);
}

.ev-table .ev {
  overflow-wrap: anywhere;
}

.ev-table th,
.ev-table td {
  padding: 5px 6px;
  border-bottom: 1px solid var(--color-border-light);
  text-align: left;
  vertical-align: top;
}

.ev-table th {
  color: var(--color-text-muted);
  font-weight: var(--weight-semibold);
}

.ev-table .ev {
  color: var(--color-text-secondary);
}

.conf {
  padding: 1px 6px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
}

.conf-high {
  color: var(--color-success-text);
  border-color: var(--color-success-text);
}

.conf-medium {
  color: var(--color-warning-text);
  border-color: var(--color-warning-text);
}

.conf-low {
  color: var(--color-error-text);
  border-color: var(--color-error-text);
}

.ai-notes {
  margin: var(--space-2) 0 var(--space-1);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

/** 弹窗内的分段控件 */
.dialog-segmented {
  align-self: flex-start;
  background: var(--color-bg-subtle);
}

.meta-grid {
  display: grid;
  grid-template-columns: 64px 1fr;
  gap: 6px var(--space-3);
  font-size: var(--text-sm);
  margin: 0 0 var(--space-3);
}

.meta-grid .k {
  color: var(--color-text-muted);
}

.summary-block {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.content {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: var(--text-sm);
  line-height: var(--leading-loose);
  background: var(--color-bg-subtle);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  max-height: 300px;
  overflow-y: auto;
}

.reg {
  display: inline-block;
  margin-top: var(--space-3);
  text-decoration: none;
}

.form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.form label {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.form .row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.hint {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.hint.muted {
  color: var(--color-text-muted);
}

.warn-box {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  background: var(--color-warning-bg);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.warn-box svg {
  flex-shrink: 0;
  margin-top: 1px;
}

.error {
  color: var(--color-error-text);
  font-size: var(--text-sm);
}

.result {
  border-top: 1px solid var(--color-border-light);
  padding-top: var(--space-3);
  font-size: var(--text-sm);
}

.result ul {
  margin: 6px 0 0;
  padding-left: 18px;
}

.result .warn {
  color: var(--color-warning-text);
}

@media (max-width: 767px) {
  .form .row {
    grid-template-columns: 1fr;
  }

  .activity-head {
    align-items: flex-start;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1;
  }

  .ac-card {
    gap: var(--space-3);
    padding: var(--space-3);
  }

  .date {
    width: 48px;
    min-height: 48px;
  }

  .date .day {
    font-size: var(--text-lg);
  }

  .go {
    display: none;
  }
}
.banner-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}
</style>
