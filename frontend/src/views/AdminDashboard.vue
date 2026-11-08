<script setup>
import { computed, h, ref, onMounted, onBeforeUnmount } from 'vue'
import { NDataTable } from 'naive-ui'
import * as api from '../api/admin'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import ModalShell from '../components/common/ModalShell.vue'
import TaskStatus from '../components/common/TaskStatus.vue'
import ChartPanel from '../components/space/SpaceChart.vue'
import { notify } from '../composables/useNotice'
import { useBackgroundTask } from '../composables/useBackgroundTask'
import { borrowStatusMeta } from '../utils/displayLabels'
import { displayBorrowStatus } from '../utils/borrowing'
import { formatDate, formatDateTime, formatNumber } from '../utils/format'
import { isImeEnter } from '../utils/keyboard'
import { CHART_COLORS, CHART_STATUS_COLORS } from '../utils/chartTheme'

const PAGE_SIZE = 50
const error = ref(null)

const activeTab = ref('stats')

// 用户表在窄屏只保留用户名与操作，避免固定操作列把用户名挤成逐字换行。
const isMobile = ref(false)
function syncViewport() {
  if (typeof window === 'undefined') return
  isMobile.value = window.innerWidth <= 767
}
syncViewport()
onMounted(() => {
  syncViewport()
  window.addEventListener('resize', syncViewport)
})
onBeforeUnmount(() => window.removeEventListener('resize', syncViewport))

const tabs = [
  { key: 'stats', label: '概览' },
  { key: 'books', label: '图书管理' },
  { key: 'users', label: '用户管理' },
  { key: 'borrowing', label: '借阅管理' },
  { key: 'indexes', label: '索引管理' },
]

// 概览
const stats = ref(null)
const statsLoading = ref(false)

async function fetchStats() {
  statsLoading.value = true
  error.value = null
  try {
    stats.value = await api.getAdminStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '概览加载失败')
  } finally {
    statsLoading.value = false
  }
}

const statCards = [
  { key: 'total_books', label: '图书总数', icon: 'book-open' },
  { key: 'total_regulations', label: '规章制度', icon: 'clipboard-list' },
  { key: 'total_knowledge', label: '知识条目', icon: 'file-text' },
  { key: 'active_borrowing', label: '借阅中', icon: 'user' },
  { key: 'total_sessions', label: '会话数量', icon: 'message-circle' },
  { key: 'total_users', label: '用户数', icon: 'bar-chart' },
]

// 索引管理
const indexStatus = ref(null)
const indexLoading = ref(false)
const indexError = ref('')
const indexNotice = ref('')
const indexStarting = ref(false)

// 手写 setInterval 轮询骨架退役，交给 useBackgroundTask：索引任务的状态端点
// （GET /admin/indexes/jobs/{id}）不在管理员任务表上，用 pollFn 自带读取器，
// 快照字段由 composable 的归一化层对齐成 BackgroundTaskOut 形状。提交不走
// start()：POST 的 409（已有任务在跑）要原样抛回确认弹窗，由弹窗内的错误行承接。
const indexTask = useBackgroundTask()
const indexJobDismissed = ref(false)
// 任务卡快照来自轮询；用户「关闭」终态卡后隐藏，新一轮任务会把开关翻回来。
const indexJob = computed(() => (indexJobDismissed.value ? null : indexTask.task.value))

const indexBusy = computed(() => indexStarting.value || indexTask.running.value)

const indexPercent = computed(() => {
  const job = indexJob.value
  if (!job?.total) return job?.status === 'done' ? 100 : 0
  return Math.min(100, Math.round((job.done / job.total) * 100))
})

// 已耗时按任务自带的 started_at 就地换算：轮询每 1.5s 更新一次 indexJob，
// 计算属性随之刷新，不需要额外的秒级定时器；started_at 缺失时按 0 显示。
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

/**
 * 公开索引与归档保留分开统计。
 *
 * 特藏有 1 万多条归档资料，它们保留向量但不参与公开检索。把归档并入总数、
 * 图表或饼图会让 229 条公开索引完全看不见 —— 那不是规模问题，是口径用错。
 */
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

/**
 * 索引任务的轮询接线：pollFn 读索引任务自己的状态端点；done/failed 终态都换成
 * 结果摘要并静默刷新状态（与旧轮询一致）；轮询读取失败（含进程重启后的 404）
 * 写错误横幅 —— composable 已同时清空快照，indexBusy 不会把刷新、清理与重建
 * 按钮永久锁死，仍在前台运行的任务会被「刷新状态」重新发现。
 */
const indexJobWatch = {
  pollFn: (jobId) => api.getIndexJob(jobId),
  async onDone(_result, job) {
    indexNotice.value = jobSummary(job)
    await fetchIndexStatus({ quiet: true })
  },
  async onError(e, job) {
    if (job) {
      // 服务端确认的终态失败：与 done 同样给摘要并刷新，这不是读取故障。
      indexNotice.value = jobSummary(job)
      await fetchIndexStatus({ quiet: true })
      return
    }
    indexError.value = extractErrorMessage(e, '索引任务状态读取失败')
  },
}

function jobSummary(job) {
  const errors = (job?.results || []).reduce((sum, item) => sum + (item.errors || 0), 0)
  if (job?.status === 'failed') return `索引任务失败：${job.error || '未知错误'}`
  if (job?.status === 'done') {
    return errors ? `索引任务完成，但有 ${errors} 条失败` : '索引任务完成。'
  }
  return ''
}

async function fetchIndexStatus({ quiet = false } = {}) {
  if (!quiet) indexLoading.value = true
  indexError.value = ''
  try {
    const data = await api.getIndexStatus()
    indexStatus.value = data
    if (data.active_job?.status === 'running') {
      // 进程里已有任务在跑（页面刚打开或换页回来）：直接接管轮询；同一任务
      // 的重复发现由 composable 去重，不会起第二条循环。
      indexJobDismissed.value = false
      indexTask.poll(data.active_job.id, indexJobWatch)
    }
  } catch (e) {
    indexError.value = extractErrorMessage(e, '索引状态加载失败')
  } finally {
    if (!quiet) indexLoading.value = false
  }
}

async function startIndexJob(promise) {
  indexStarting.value = true
  indexError.value = ''
  indexNotice.value = ''
  try {
    const job = await promise
    indexNotice.value = '索引任务已启动，完成后会自动刷新状态。'
    indexJobDismissed.value = false
    // POST 成功即接管轮询；终态摘要与状态刷新由 indexJobWatch 接线，
    // 进度、耗时（indexJobElapsed）仍读同一份任务快照。
    indexTask.poll(job.id, indexJobWatch)
    // 统一确认约定：任务成功启动才算确认通过，确认弹窗由 runConfirm 关闭。
    return true
  } finally {
    indexStarting.value = false
  }
}

function startRebuild(collection) {
  return startIndexJob(api.rebuildIndex(collection))
}

function startRebuildAll(includeSpecial) {
  return startIndexJob(api.rebuildAllIndexes(includeSpecial))
}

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
    // 统一确认约定：清理成功才关闭确认弹窗。
    return true
  } finally {
    indexStarting.value = false
  }
}

// 统一确认弹窗：全页共用一个实例与一套状态；动作返回 true 才关闭弹窗，
// 失败时错误留在弹窗内可直接重试。errorText 保留各链路原有的报错兜底文案。
const confirmDialog = ref(null)
const confirmBusy = ref(false)
const confirmError = ref('')

function askConfirm(message, action, { title = '确认操作', errorText = '操作失败' } = {}) {
  confirmError.value = ''
  confirmBusy.value = false
  confirmDialog.value = { title, message, action, errorText }
}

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
  })
}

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
    },
  )
}

function confirmCleanOrphans() {
  const count = indexStatus.value?.summary?.orphan_vectors || 0
  askConfirm(
    count
      ? `将删除 ${formatNumber(count)} 个数据库里已不存在条目的向量；归档特藏向量不会被删除。`
      : '当前没有孤儿向量。',
    () => startCleanOrphans(),
    { title: '清理孤儿向量', errorText: '索引操作失败' },
  )
}

function dismissIndexJob() {
  indexJobDismissed.value = true
  indexNotice.value = ''
}

// 图书管理
const books = ref([])
const booksLoading = ref(false)
const booksPage = ref(1)
const booksTotal = ref(0)
const bookQuery = ref('')
const showBookDialog = ref(false)
const editingBook = ref(null)
// 弹窗内的错误与提交态：错误写在页面横幅上会被弹窗遮罩挡住（z-1000），
// 用户在弹窗里看不到任何反馈，还会双击重复创建。
const bookError = ref('')
const bookSaving = ref(false)
const bookForm = ref({
  title: '',
  author: '',
  isbn: '',
  marc_no: '',
  call_no: '',
  publisher: '',
  category: '',
  status: 'available',
  location_id: null,
})

let booksSeq = 0

async function fetchBooks(page = booksPage.value) {
  const ticket = ++booksSeq
  booksLoading.value = true
  error.value = null
  try {
    const data = await api.listAdminBooks({ q: bookQuery.value.trim(), page, size: PAGE_SIZE })
    if (ticket !== booksSeq) return
    books.value = data.items
    booksTotal.value = data.total
    booksPage.value = data.page
  } catch (e) {
    if (ticket === booksSeq) error.value = extractErrorMessage(e, '图书列表加载失败')
  } finally {
    if (ticket === booksSeq) booksLoading.value = false
  }
}

function searchBooks() {
  booksPage.value = 1
  fetchBooks(1)
}

function onBookSearchEnter(event) {
  if (isImeEnter(event)) return
  searchBooks()
}

function changeBooksPage(page) {
  fetchBooks(page)
}

function openBookDialog(book) {
  editingBook.value = book || null
  if (book) {
    bookForm.value = { ...book }
  } else {
    bookForm.value = {
      title: '',
      author: '',
      isbn: '',
      marc_no: '',
      call_no: '',
      publisher: '',
      category: '',
      status: 'available',
      location_id: null,
    }
  }
  bookError.value = ''
  showBookDialog.value = true
}

async function saveBook() {
  bookSaving.value = true
  bookError.value = ''
  try {
    const payload = { ...bookForm.value }
    if (editingBook.value) {
      // 编辑时显式传 null 表示清空位置；后端会区分“未提交”和“显式清空”。
      payload.location_id = payload.location_id || null
      await api.updateBook(editingBook.value.id, payload)
    } else {
      if (!payload.location_id) delete payload.location_id
      await api.createBook(payload)
      booksPage.value = 1
      // 新建后回到完整列表，否则当前搜索词会把新书过滤掉，看起来像没保存成功。
      bookQuery.value = ''
    }
    showBookDialog.value = false
    await fetchBooks()
  } catch (e) {
    bookError.value = extractErrorMessage(e, '保存图书失败')
  } finally {
    bookSaving.value = false
  }
}

async function deleteBook(book) {
  askConfirm(
    `确定删除《${book.title}》？`,
    async () => {
      try {
        await api.deleteBook(book.id)
        if (books.value.length === 1 && booksPage.value > 1) booksPage.value -= 1
        await fetchBooks()
        return true
      } catch (e) {
        confirmError.value = extractErrorMessage(e, '删除失败')
        return false
      }
    },
    { errorText: '删除失败' },
  )
}

// 用户管理
const users = ref([])
const usersLoading = ref(false)
const usersPage = ref(1)
const usersTotal = ref(0)
const showUserDialog = ref(false)
const editingUser = ref(null)
const userError = ref('')
const userSaving = ref(false)
const userForm = ref({
  username: '',
  password: '',
  full_name: '',
  role: 'student',
  department: '',
  major: '',
  grade: '',
})
const resetPwdUserId = ref(null)
const resetPwdUsername = ref('')
const newPassword = ref('')
const showPwdDialog = ref(false)
const pwdError = ref('')
const pwdSaving = ref(false)

let usersSeq = 0

async function fetchUsers(page = usersPage.value) {
  const ticket = ++usersSeq
  usersLoading.value = true
  error.value = null
  try {
    const data = await api.listAdminUsers({ page, size: PAGE_SIZE })
    if (ticket !== usersSeq) return
    users.value = data.items
    usersTotal.value = data.total
    usersPage.value = data.page
  } catch (e) {
    if (ticket === usersSeq) error.value = extractErrorMessage(e, '用户列表加载失败')
  } finally {
    if (ticket === usersSeq) usersLoading.value = false
  }
}

function changeUsersPage(page) {
  fetchUsers(page)
}

function openUserDialog(user) {
  editingUser.value = user || null
  if (user) {
    userForm.value = {
      username: user.username,
      password: '',
      full_name: user.full_name || '',
      role: user.role,
      department: user.department || '',
      major: user.major || '',
      grade: user.grade || '',
    }
  } else {
    userForm.value = {
      username: '',
      password: '',
      full_name: '',
      role: 'student',
      department: '',
      major: '',
      grade: '',
    }
  }
  userError.value = ''
  showUserDialog.value = true
}

async function saveUser() {
  userSaving.value = true
  userError.value = ''
  try {
    if (editingUser.value) {
      await api.updateUser(editingUser.value.id, {
        full_name: userForm.value.full_name || null,
        role: userForm.value.role,
        department: userForm.value.department || null,
        major: userForm.value.major || null,
        grade: userForm.value.grade || null,
      })
    } else {
      await api.createUser(userForm.value)
      usersPage.value = 1
    }
    showUserDialog.value = false
    await fetchUsers()
  } catch (e) {
    userError.value = extractErrorMessage(e, '保存用户失败')
  } finally {
    userSaving.value = false
  }
}

function openPwdDialog(user) {
  resetPwdUserId.value = user.id
  resetPwdUsername.value = user.username || ''
  newPassword.value = ''
  pwdError.value = ''
  showPwdDialog.value = true
}

async function resetPassword() {
  pwdSaving.value = true
  pwdError.value = ''
  try {
    await api.resetUserPassword(resetPwdUserId.value, newPassword.value)
    showPwdDialog.value = false
    notify(`已重置「${resetPwdUsername.value}」的密码，原密码已失效。`, 'success')
  } catch (e) {
    pwdError.value = extractErrorMessage(e, '重置密码失败')
  } finally {
    pwdSaving.value = false
  }
}

// 借阅管理
const records = ref([])
const recordsLoading = ref(false)
const recordsPage = ref(1)
const recordsTotal = ref(0)

let recordsSeq = 0

async function fetchRecords(page = recordsPage.value) {
  const ticket = ++recordsSeq
  recordsLoading.value = true
  error.value = null
  try {
    const data = await api.listAdminBorrowing({ page, size: PAGE_SIZE })
    if (ticket !== recordsSeq) return
    records.value = data.items
    recordsTotal.value = data.total
    recordsPage.value = data.page
  } catch (e) {
    if (ticket === recordsSeq) error.value = extractErrorMessage(e, '借阅记录加载失败')
  } finally {
    if (ticket === recordsSeq) recordsLoading.value = false
  }
}

function changeRecordsPage(page) {
  fetchRecords(page)
}

async function returnBook(id) {
  askConfirm(
    '确认归还？',
    async () => {
      try {
        await api.returnBorrowing(id)
        await fetchRecords()
        return true
      } catch (e) {
        confirmError.value = extractErrorMessage(e, '归还失败')
        return false
      }
    },
    { errorText: '归还失败' },
  )
}

// tab 切换
function switchTab(key, event) {
  activeTab.value = key
  error.value = null
  // 窄屏页签可能横向滚动；切到被折叠的页签时把它带回可视区。
  event?.currentTarget?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  if (key === 'stats' && !stats.value) fetchStats()
  if (key === 'books' && books.value.length === 0) fetchBooks()
  if (key === 'users' && users.value.length === 0) fetchUsers()
  if (key === 'borrowing' && records.value.length === 0) fetchRecords()
  if (key === 'indexes' && !indexStatus.value) fetchIndexStatus()
}

// ---- NDataTable 适配 ----
// 表格数据来自服务端分页：给 pagination 传 itemCount 即进入远程模式，
// 翻页/跳页由 Naive 的分页条接管（PagerBar 在本页退役）。
// 动作按钮沿用全局 .btn 类，与管理端其余按钮同一副面孔。

/** 远程分页对象：page / itemCount 跟着各表的 ref 走。 */
function tablePagination(pageRef, totalRef, onChange) {
  return computed(() => ({
    page: pageRef.value,
    pageSize: PAGE_SIZE,
    itemCount: totalRef.value,
    onChange,
    // 图书 45 万册 ≈ 九千页，跳页是刚需
    showQuickJumper: true,
  }))
}

const booksPagination = tablePagination(booksPage, booksTotal, changeBooksPage)
const usersPagination = tablePagination(usersPage, usersTotal, changeUsersPage)
const recordsPagination = tablePagination(recordsPage, recordsTotal, changeRecordsPage)

function renderBadge(label, badgeClass) {
  return h('span', { class: ['badge', badgeClass] }, label)
}

/** 表格里的动作按钮：图标 + 文案，沿用全局 .btn（自带 inline-flex 对齐）。 */
function actionBtn(label, iconName, btnClass, onClick) {
  return h('button', { class: ['btn', 'btn-sm', btnClass], onClick }, [
    h(AppIcon, { name: iconName, size: 13 }),
    label,
  ])
}

const bookColumns = [
  { title: '书名', key: 'title', ellipsis: { tooltip: true } },
  { title: '作者', key: 'author', render: (row) => row.author || '—' },
  { title: '分类', key: 'category', render: (row) => row.category || '—' },
  {
    title: '状态',
    key: 'status',
    render: (row) =>
      row.status === 'available'
        ? renderBadge('可借', 'badge-success')
        : row.status === 'borrowed'
          ? renderBadge('已借出', 'badge-info')
          : renderBadge('已预约', 'badge-warning'),
  },
  {
    title: '操作',
    key: 'actions',
    width: 150,
    fixed: 'right',
    render: (row) =>
      h('div', { style: 'display: flex; gap: 6px' }, [
        actionBtn('编辑', 'pencil', 'btn-secondary', () => openBookDialog(row)),
        actionBtn('删除', 'trash2', 'btn-ghost-danger', () => deleteBook(row)),
      ]),
  },
]

const userColumns = computed(() => [
  { title: '用户名', key: 'username', width: isMobile.value ? 150 : undefined },
  ...(isMobile.value
    ? []
    : [
        { title: '姓名', key: 'full_name', render: (row) => row.full_name || '—' },
        {
          title: '角色',
          key: 'role',
          render: (row) =>
            row.role === 'admin'
              ? renderBadge('管理员', 'badge-warning')
              : row.role === 'teacher'
                ? renderBadge('教师', 'badge-success')
                : renderBadge('学生', 'badge-info'),
        },
        { title: '院系', key: 'department', render: (row) => row.department || '—' },
      ]),
  {
    title: '操作',
    key: 'actions',
    width: isMobile.value ? 170 : 180,
    fixed: 'right',
    render: (row) =>
      h('div', { style: 'display: flex; gap: 6px' }, [
        actionBtn('编辑', 'pencil', 'btn-secondary', () => openUserDialog(row)),
        actionBtn('重置密码', 'refresh-cw', 'btn-ghost', () => openPwdDialog(row)),
      ]),
  },
])

const userScrollX = computed(() => (isMobile.value ? undefined : 640))

const recordColumns = [
  { title: '借阅人', key: 'user_name', render: (row) => row.user_name || '—' },
  { title: '书名', key: 'book_title', ellipsis: { tooltip: true } },
  { title: '借阅日期', key: 'borrowed_at', render: (row) => formatDate(row.borrowed_at) },
  { title: '到期日期', key: 'due_date' },
  {
    title: '状态',
    key: 'status',
    render: (row) => {
      // 后端只存 borrowed/returned，逾期是「到期日早于今天」的派生状态。
      // 直接用原始 status 会让同一条记录在读者页显示「已逾期」、在这里显示
      // 「借阅中」—— 两个页面各有一副面孔。
      const meta = borrowStatusMeta(displayBorrowStatus(row))
      return renderBadge(meta.label, meta.badge)
    },
  },
  {
    title: '操作',
    key: 'actions',
    width: 110,
    fixed: 'right',
    render: (row) =>
      ['borrowed', 'overdue'].includes(displayBorrowStatus(row))
        ? actionBtn('确认归还', 'check-circle', 'btn-primary', () => returnBook(row.id))
        : h('span', { style: 'color: var(--color-text-muted); font-size: var(--text-sm)' }, '—'),
  },
]

onMounted(fetchStats)
</script>

<template>
  <div class="admin-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">管理</p>
        <h1>管理仪表盘</h1>
        <p class="page-subtitle">查看向量状态、馆藏、用户与借阅数据</p>
      </div>
    </header>

    <!-- 错误提示 -->
    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="16" />
        <span>{{ error }}</span>
      </span>
      <button class="btn btn-ghost btn-sm" @click="error = null">关闭</button>
    </div>
    <!--
      分区切换做成「分段控件」而不是 ARIA tabs：tabs 模式要求 tabpanel + 方向键 + roving tabindex，
      三者缺一就会被读屏宣布为 tab 却按不了左右键。这里只需「可切换的按钮组」，用 group + aria-pressed
      表达选中态，与 InsightsView / LatestNewsView 已有的分段控件同一范式。
    -->
    <div class="tab-bar" role="group" aria-label="管理仪表盘分区">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="tab-btn"
        type="button"
        :class="{ active: activeTab === tab.key }"
        :aria-pressed="activeTab === tab.key"
        @click="switchTab(tab.key, $event)"
      >
        {{ tab.label }}
      </button>
    </div>

    <!-- 概览 -->
    <div v-if="activeTab === 'stats'">
      <div v-if="statsLoading" class="status-msg">加载中…</div>
      <div v-else-if="stats" class="stats-grid">
        <div v-for="card in statCards" :key="card.key" class="stat-card">
          <AppIcon :name="card.icon" :size="28" class="stat-icon" />
          <div class="stat-value">{{ formatNumber(stats[card.key]) }}</div>
          <div class="stat-label">{{ card.label }}</div>
        </div>
      </div>
    </div>

    <!-- 索引管理 -->
    <div v-if="activeTab === 'indexes'" class="index-page">
      <div class="index-head">
        <div>
          <h2>索引状态</h2>
          <p class="sub">公开的索引标记、Chroma 实际向量与待处理异常</p>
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
      </div>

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
            >{{ indexJob.phase }} · {{ formatNumber(indexJob.done) }} /
            {{ formatNumber(indexJob.total) }}</span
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
            <h3>公开索引覆盖</h3>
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
            <h3>公开向量分布</h3>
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
                <h3>{{ item.label }}</h3>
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
    </div>

    <!-- 图书管理 -->
    <div v-if="activeTab === 'books'">
      <div class="tab-header">
        <label class="search-field admin-book-search">
          <AppIcon name="search" :size="14" />
          <input
            v-model="bookQuery"
            type="search"
            placeholder="书名、作者、ISBN、索书号或记录号"
            aria-label="检索图书"
            @keydown.enter="onBookSearchEnter"
          />
        </label>
        <button class="btn btn-secondary" type="button" @click="searchBooks">搜索</button>
        <button class="btn btn-primary" @click="openBookDialog(null)">+ 新增图书</button>
      </div>
      <div class="table-shell">
        <n-data-table
          :columns="bookColumns"
          :data="books"
          :loading="booksLoading"
          remote
          :pagination="booksPagination"
          :row-key="(row) => row.id"
          size="small"
          :bordered="false"
          :scroll-x="640"
        />
      </div>
    </div>

    <!-- 用户管理 -->
    <div v-if="activeTab === 'users'">
      <div class="tab-header">
        <button class="btn btn-primary" @click="openUserDialog(null)">+ 新增用户</button>
      </div>
      <div class="table-shell">
        <n-data-table
          :columns="userColumns"
          :data="users"
          :loading="usersLoading"
          remote
          :pagination="usersPagination"
          :row-key="(row) => row.id"
          size="small"
          :bordered="false"
          :scroll-x="userScrollX"
        />
      </div>
    </div>

    <!-- 借阅管理 -->
    <div v-if="activeTab === 'borrowing'">
      <div class="table-shell">
        <n-data-table
          :columns="recordColumns"
          :data="records"
          :loading="recordsLoading"
          remote
          :pagination="recordsPagination"
          :row-key="(row) => row.id"
          size="small"
          :bordered="false"
          :scroll-x="720"
        />
      </div>
    </div>

    <!-- 图书弹窗 -->
    <ModalShell
      v-if="showBookDialog"
      :show="true"
      :title="editingBook ? '编辑图书' : '新增图书'"
      max-width="640px"
      @close="showBookDialog = false"
    >
      <div class="form-group">
        <label for="admin-book-title">书名 *</label>
        <input id="admin-book-title" v-model="bookForm.title" class="form-input" maxlength="200" />
      </div>
      <div class="form-row">
        <div class="form-group">
          <label for="admin-book-author">作者</label>
          <input id="admin-book-author" v-model="bookForm.author" class="form-input" maxlength="100" />
        </div>
        <div class="form-group">
          <label for="admin-book-isbn">ISBN</label>
          <input id="admin-book-isbn" v-model="bookForm.isbn" class="form-input" maxlength="20" />
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label for="admin-book-publisher">出版社</label>
          <input id="admin-book-publisher" v-model="bookForm.publisher" class="form-input" maxlength="100" />
        </div>
        <div class="form-group">
          <label for="admin-book-category">分类</label>
          <input id="admin-book-category" v-model="bookForm.category" class="form-input" maxlength="50" />
        </div>
      </div>
      <!--
        索书号与书目记录号：导入的 45 万册馆藏唯一的精确检索入口就是这两个字段。
        表单里缺了它们，管理端新增的书就永远搜不到 —— 演示「新增书 → 按编号查」
        这条链路时会断在这里。
      -->
      <div class="form-row">
        <div class="form-group">
          <label for="admin-book-call-no">索书号</label>
          <input
            id="admin-book-call-no"
            v-model="bookForm.call_no"
            class="form-input"
            maxlength="60"
            placeholder="如 I247.5/628.99"
          />
        </div>
        <div class="form-group">
          <label for="admin-book-marc-no">书目记录号</label>
          <input
            id="admin-book-marc-no"
            v-model="bookForm.marc_no"
            class="form-input"
            maxlength="60"
            placeholder="如 M00001234（需唯一）"
          />
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label for="admin-book-status">状态</label>
          <select id="admin-book-status" v-model="bookForm.status" class="form-select">
            <option value="available">可借</option>
            <option value="borrowed">已借出</option>
            <option value="reserved">已预约</option>
          </select>
        </div>
        <div class="form-group">
          <label for="admin-book-location">馆藏位置</label>
          <input
            id="admin-book-location"
            v-model.number="bookForm.location_id"
            type="number"
            class="form-input"
          />
        </div>
      </div>
      <p v-if="bookError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ bookError }}</span>
        </span>
      </p>
      <template #footer>
        <button class="btn btn-secondary" :disabled="bookSaving" @click="showBookDialog = false">取消</button>
        <button class="btn btn-primary" :disabled="!bookForm.title || bookSaving" @click="saveBook">
          {{ bookSaving ? '保存中…' : '保存' }}
        </button>
      </template>
    </ModalShell>

    <!-- 用户弹窗 -->
    <ModalShell
      v-if="showUserDialog"
      :show="true"
      :title="editingUser ? '编辑用户' : '新增用户'"
      max-width="640px"
      @close="showUserDialog = false"
    >
      <div v-if="!editingUser" class="form-row">
        <div class="form-group">
          <label for="admin-user-username">用户名 *</label>
          <input
            id="admin-user-username"
            v-model="userForm.username"
            class="form-input"
            minlength="3"
            maxlength="50"
          />
        </div>
        <div class="form-group">
          <label for="admin-user-password">密码 *</label>
          <input
            id="admin-user-password"
            v-model="userForm.password"
            type="password"
            autocomplete="new-password"
            class="form-input"
            minlength="6"
          />
          <p class="form-hint">至少 6 位</p>
        </div>
      </div>
      <div class="form-group">
        <label for="admin-user-name">姓名</label>
        <input id="admin-user-name" v-model="userForm.full_name" class="form-input" />
      </div>
      <div class="form-row">
        <div class="form-group">
          <label for="admin-user-role">角色</label>
          <select id="admin-user-role" v-model="userForm.role" class="form-select">
            <option value="student">学生</option>
            <option value="teacher">教师</option>
            <option value="admin">管理员</option>
          </select>
        </div>
        <div class="form-group">
          <label for="admin-user-department">院系</label>
          <input id="admin-user-department" v-model="userForm.department" class="form-input" />
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label for="admin-user-major">专业</label>
          <input id="admin-user-major" v-model="userForm.major" class="form-input" />
        </div>
        <div class="form-group">
          <label for="admin-user-grade">年级</label>
          <input id="admin-user-grade" v-model="userForm.grade" class="form-input" />
        </div>
      </div>
      <p v-if="userError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ userError }}</span>
        </span>
      </p>
      <template #footer>
        <button class="btn btn-secondary" :disabled="userSaving" @click="showUserDialog = false">取消</button>
        <button
          class="btn btn-primary"
          :disabled="
            (!editingUser && (!userForm.username || userForm.username.length < 3 || !userForm.password || userForm.password.length < 6)) ||
            userSaving
          "
          @click="saveUser"
        >
          {{ userSaving ? '保存中…' : '保存' }}
        </button>
      </template>
    </ModalShell>

    <!-- 重置密码弹窗 -->
    <ModalShell
      v-if="showPwdDialog"
      :show="true"
      title="重置密码"
      max-width="440px"
      @close="showPwdDialog = false"
    >
      <p class="pwd-target">
        将重置账号 <strong>@{{ resetPwdUsername }}</strong> 的密码，原密码会立即失效。
      </p>
      <div class="form-group">
        <label for="admin-new-password">新密码</label>
        <input
          id="admin-new-password"
          v-model="newPassword"
          type="password"
          autocomplete="new-password"
          class="form-input"
          minlength="6"
        />
        <p class="form-hint">至少 6 位</p>
      </div>
      <p v-if="pwdError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ pwdError }}</span>
        </span>
      </p>
      <template #footer>
        <button class="btn btn-secondary" :disabled="pwdSaving" @click="showPwdDialog = false">取消</button>
        <button
          class="btn btn-primary"
          :disabled="!newPassword || newPassword.length < 6 || pwdSaving"
          @click="resetPassword"
        >
          {{ pwdSaving ? '重置中…' : '确认重置' }}
        </button>
      </template>
    </ModalShell>

    <!-- 确认弹窗：全页共用一个实例；动作返回 true 才关闭，失败时错误留在弹窗内可重试 -->
    <ConfirmDialog
      :show="!!confirmDialog"
      :title="confirmDialog?.title || '确认操作'"
      :message="confirmDialog?.message || ''"
      :error="confirmError"
      :busy="confirmBusy"
      @confirm="runConfirm"
      @cancel="confirmDialog = null"
    />
  </div>
</template>

<style scoped>
.sub {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.admin-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* tab 栏 */
.tab-bar {
  display: flex;
  gap: 0;
  padding-bottom: 2px;
  margin-bottom: -2px;
  border-bottom: 2px solid var(--color-border);
  overflow-x: auto;
  overflow-y: clip;
  scrollbar-width: none;
}

.tab-bar::-webkit-scrollbar {
  display: none;
}

.tab-btn {
  flex: 0 0 auto;
  padding: 8px 20px;
  white-space: nowrap;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -2px;
  /* hover/active 只变文字色与下划线，显式列出以避免无关属性跟着过渡 */
  transition:
    color var(--transition-fast),
    border-bottom-color var(--transition-fast);
}

.tab-btn:hover {
  color: var(--color-text);
}

.tab-btn.active {
  color: var(--color-primary-text);
  border-bottom-color: var(--color-primary-text);
}

/* 概览 */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
}

@media (max-width: 767px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.pwd-target {
  margin: 0 0 var(--space-4);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
  font-size: var(--text-sm);
  line-height: var(--leading-body);
}

.stat-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  text-align: center;
}

.stat-icon {
  margin-bottom: var(--space-2);
  color: var(--color-primary-text);
}

.stat-value {
  font-size: var(--text-3xl);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
}

.stat-label {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-top: var(--space-1);
}

/* 共用 */
.tab-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.admin-book-search {
  flex: 1;
  min-width: 220px;
  max-width: 380px;
  margin-right: auto;
}

.form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

/* 索引管理 */
.index-page {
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

.index-head h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-lg);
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

.index-chart-card h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base);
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

/* 特藏体量最大、还带公开/归档拆分，独占一行；否则会把知识库与规章拉出大块空白。 */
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

/* 三张卡内容长度不同；按钮固定在底部，扫读时动作位始终对齐。 */
.index-card > .btn {
  margin-top: auto;
}

.index-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.index-card-head h3 {
  margin: 0 0 2px;
  font-size: var(--text-base);
}

/* 描述很长时徽章曾被压成竖排「正\n常」；状态标签必须保持一行。 */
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
  gap: 4px;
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
  .tab-btn {
    padding: 8px 10px;
  }

  .index-actions {
    justify-content: flex-start;
  }
}

@media (max-width: 767px) {
  .form-row {
    grid-template-columns: 1fr;
  }
}
</style>
