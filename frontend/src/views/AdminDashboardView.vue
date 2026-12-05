<script setup>
import { computed, h, ref, onMounted, onBeforeUnmount } from 'vue'
import { NDataTable } from 'naive-ui'
import * as api from '../api/admin'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import ModalShell from '../components/common/ModalShell.vue'
import { notify } from '../composables/useNotice'
import { borrowStatusMeta } from '../utils/displayLabels'
import { displayBorrowStatus } from '../utils/borrowing'
import { formatDate, formatNumber } from '../utils/format'
import { isImeEnter } from '../utils/keyboard'

const PAGE_SIZE = 50
const error = ref(null)
const errorAction = ref(null)

const activeTab = ref('stats')

// 用户表在窄屏只保留用户名与操作，避免固定操作列把用户名挤成逐字换行
const isMobile = ref(false)
/** 同步Viewport信息 */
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
]

// 概览
const stats = ref(null)
const statsLoading = ref(false)

/**
 * 抓取Stats信息
 */
async function fetchStats() {
  statsLoading.value = true
  error.value = null
  errorAction.value = null
  try {
    stats.value = await api.getAdminStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '概览加载失败')
    errorAction.value = () => fetchStats()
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

// 统一确认弹窗：全页共用一个实例与一套状态；动作返回 true 才关闭弹窗， 失败时错误留在弹窗内可直接重试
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

// 图书管理
const books = ref([])
const booksLoading = ref(false)
const booksPage = ref(1)
const booksTotal = ref(0)
const bookQuery = ref('')
const showBookDialog = ref(false)
const editingBook = ref(null)
// 弹窗内的错误与提交态：错误写在页面横幅上会被弹窗遮罩挡住（z-1000）， 弹窗内看不到反馈会导致重复提交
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

const locations = ref([])
const locationsLoading = ref(false)
const locationsError = ref('')

/**
 * 抓取Locations信息
 */
async function fetchLocations() {
  if (locationsLoading.value) return
  locationsLoading.value = true
  locationsError.value = ''
  try {
    locations.value = await api.listAdminLocations()
  } catch (e) {
    locationsError.value = extractErrorMessage(e, '馆藏位置加载失败')
  } finally {
    locationsLoading.value = false
  }
}

/** dismiss错误信息 */
function dismissError() {
  error.value = null
  errorAction.value = null
}

/** retry错误信息 */
function retryError() {
  const action = errorAction.value
  dismissError()
  action?.()
}

/** locationLabel信息 */
function locationLabel(location) {
  const parts = [`${location.floor} 层`, `${location.section} 区`, location.shelf]
  if (location.description) parts.push(location.description)
  return parts.join(' · ')
}

const bookSnapshot = ref('')
const bookDirty = computed(
  () => showBookDialog.value && JSON.stringify(bookForm.value) !== bookSnapshot.value,
)

let booksSeq = 0

/**
 * 抓取图书信息
 *
 * @param page 参数值
 */
async function fetchBooks(page = booksPage.value) {
  const ticket = ++booksSeq
  booksLoading.value = true
  dismissError()
  try {
    const data = await api.listAdminBooks({ q: bookQuery.value.trim(), page, size: PAGE_SIZE })
    if (ticket !== booksSeq) return
    books.value = data.items
    booksTotal.value = data.total
    booksPage.value = data.page
  } catch (e) {
    if (ticket === booksSeq) {
      error.value = extractErrorMessage(e, '图书列表加载失败')
      errorAction.value = () => fetchBooks()
    }
  } finally {
    if (ticket === booksSeq) booksLoading.value = false
  }
}

/** 检索图书信息 */
function searchBooks() {
  booksPage.value = 1
  fetchBooks(1)
}

/** 图书检索Enter信息 */
function onBookSearchEnter(event) {
  if (isImeEnter(event)) return
  searchBooks()
}

/** change图书页码信息 */
function changeBooksPage(page) {
  fetchBooks(page)
}

/**
 * 打开图书Dialog信息
 *
 * @param book 参数值
 */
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
  bookSnapshot.value = JSON.stringify(bookForm.value)
  showBookDialog.value = true
}

/**
 * request关闭图书信息
 */
function requestCloseBook() {
  if (bookSaving.value) return
  if (!bookDirty.value) {
    showBookDialog.value = false
    return
  }
  askConfirm(
    '关闭后未保存的图书修改会丢失。',
    async () => {
      showBookDialog.value = false
      return true
    },
    { title: '放弃修改', tone: 'danger', confirmLabel: '放弃修改', errorText: '关闭失败' },
  )
}

/**
 * 保存图书信息
 */
async function saveBook() {
  bookSaving.value = true
  bookError.value = ''
  try {
    const payload = { ...bookForm.value }
    if (editingBook.value) {
      // 编辑时显式传 null 表示清空位置；后端会区分“未提交”和“显式清空”
      payload.location_id = payload.location_id || null
      await api.updateBook(editingBook.value.id, payload)
    } else {
      if (!payload.location_id) delete payload.location_id
      await api.createBook(payload)
      booksPage.value = 1
      // 新建后回到完整列表，否则当前搜索词会把新书过滤掉，看起来像没保存成功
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

/**
 * 删除图书信息
 *
 * @param book 参数值
 */
async function deleteBook(book) {
  askConfirm(
    `确定删除《${book.title}》？`,
    async () => {
      await api.deleteBook(book.id)
      if (books.value.length === 1 && booksPage.value > 1) booksPage.value -= 1
      await fetchBooks()
      return true
    },
    { title: '删除图书', errorText: '删除失败', tone: 'danger', confirmLabel: '删除' },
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
const userSnapshot = ref('')
const userDirty = computed(
  () => showUserDialog.value && JSON.stringify(userForm.value) !== userSnapshot.value,
)
const resetPwdUserId = ref(null)
const resetPwdUsername = ref('')
const newPassword = ref('')
const showPwdDialog = ref(false)
const pwdError = ref('')
const pwdSaving = ref(false)

let usersSeq = 0

/**
 * 抓取用户信息
 *
 * @param page 参数值
 */
async function fetchUsers(page = usersPage.value) {
  const ticket = ++usersSeq
  usersLoading.value = true
  dismissError()
  try {
    const data = await api.listAdminUsers({ page, size: PAGE_SIZE })
    if (ticket !== usersSeq) return
    users.value = data.items
    usersTotal.value = data.total
    usersPage.value = data.page
  } catch (e) {
    if (ticket === usersSeq) {
      error.value = extractErrorMessage(e, '用户列表加载失败')
      errorAction.value = () => fetchUsers()
    }
  } finally {
    if (ticket === usersSeq) usersLoading.value = false
  }
}

/** change用户页码信息 */
function changeUsersPage(page) {
  fetchUsers(page)
}

/**
 * 打开用户Dialog信息
 *
 * @param user 参数值
 */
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
  userSnapshot.value = JSON.stringify(userForm.value)
  showUserDialog.value = true
}

/**
 * request关闭用户信息
 */
function requestCloseUser() {
  if (userSaving.value) return
  if (!userDirty.value) {
    showUserDialog.value = false
    return
  }
  askConfirm(
    '关闭后未保存的用户修改会丢失。',
    async () => {
      showUserDialog.value = false
      return true
    },
    { title: '放弃修改', tone: 'danger', confirmLabel: '放弃修改', errorText: '关闭失败' },
  )
}

/**
 * 保存用户信息
 */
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

/** 打开PwdDialog信息 */
function openPwdDialog(user) {
  resetPwdUserId.value = user.id
  resetPwdUsername.value = user.username || ''
  newPassword.value = ''
  pwdError.value = ''
  showPwdDialog.value = true
}

/**
 * 重置Password信息
 */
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

/**
 * 抓取Records信息
 *
 * @param page 参数值
 */
async function fetchRecords(page = recordsPage.value) {
  const ticket = ++recordsSeq
  recordsLoading.value = true
  dismissError()
  try {
    const data = await api.listAdminBorrowing({ page, size: PAGE_SIZE })
    if (ticket !== recordsSeq) return
    records.value = data.items
    recordsTotal.value = data.total
    recordsPage.value = data.page
  } catch (e) {
    if (ticket === recordsSeq) {
      error.value = extractErrorMessage(e, '借阅记录加载失败')
      errorAction.value = () => fetchRecords()
    }
  } finally {
    if (ticket === recordsSeq) recordsLoading.value = false
  }
}

/** changeRecords页码信息 */
function changeRecordsPage(page) {
  fetchRecords(page)
}

/** return图书信息 */
async function returnBook(id) {
  askConfirm(
    '确认归还？',
    async () => {
      await api.returnBorrowing(id)
      await fetchRecords()
      return true
    },
    { title: '归还图书', errorText: '归还失败', confirmLabel: '确认归还' },
  )
}

// tab 切换
/** switch标签页信息 */
function switchTab(key, event) {
  activeTab.value = key
  dismissError()
  // 窄屏页签可能横向滚动；切到被折叠的页签时把它带回可视区
  event?.currentTarget?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  if (key === 'stats' && !stats.value) fetchStats()
  if (key === 'books' && books.value.length === 0) fetchBooks()
  if (key === 'books' && locations.value.length === 0) fetchLocations()
  if (key === 'users' && users.value.length === 0) fetchUsers()
  if (key === 'borrowing' && records.value.length === 0) fetchRecords()
}

// NDataTable 适配 表格数据来自服务端分页：给 pagination 传 itemCount 即进入远程模式， 翻页/跳页由 Naive 的分页条接管（PagerBar 在本页退役）

/** 远程分页对象：page / itemCount 跟着各表的 ref 走 */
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

/** 渲染Badge信息 */
function renderBadge(label, badgeClass) {
  return h('span', { class: ['badge', badgeClass] }, label)
}

/** 用户角色Badge信息 */
function userRoleBadge(role) {
  if (role === 'admin') return renderBadge('管理员', 'badge-warning')
  if (role === 'teacher') return renderBadge('教师', 'badge-success')
  return renderBadge('学生', 'badge-info')
}

/** 表格里的动作按钮：图标 + 文案，沿用全局 .btn（自带 inline-flex 对齐） */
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
  {
    title: '用户名',
    key: 'username',
    width: isMobile.value ? 170 : undefined,
    // 窄屏隐藏了角色列，把徽章并入用户名单元格，管理员仍能一眼区分账号角色
    render: (row) =>
      isMobile.value
        ? h('div', { style: 'display: flex; flex-direction: column; gap: 2px; min-width: 0' }, [
            h('span', { style: 'overflow: hidden; text-overflow: ellipsis' }, row.username),
            userRoleBadge(row.role),
          ])
        : row.username,
  },
  ...(isMobile.value
    ? []
    : [
        { title: '姓名', key: 'full_name', render: (row) => row.full_name || '—' },
        { title: '角色', key: 'role', render: (row) => userRoleBadge(row.role) },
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
      // 后端只存 borrowed/returned，逾期是「到期日早于今天」的派生状态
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
onMounted(fetchLocations)
</script>

<template>
  <div class="admin-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">管理</p>
        <h1>管理仪表盘</h1>
        <p class="page-subtitle">查看馆藏、用户与借阅数据</p>
      </div>
    </header>

    <!-- 错误提示 -->
    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="16" />
        <span>{{ error }}</span>
      </span>
      <button v-if="errorAction" class="btn btn-secondary btn-sm" @click="retryError">重试</button>
      <button v-else class="btn btn-ghost btn-sm" @click="dismissError">关闭</button>
    </div>
    <!-- 分区切换做成「分段控件」而不是 ARIA tabs：tabs 模式要求 tabpanel + 方向键 + roving tabindex， -->
    <div class="segmented admin-tabs" role="group" aria-label="管理仪表盘分区">
      <button
        v-for="tab in tabs"
        :key="tab.key"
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
      @close="requestCloseBook"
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
      <!-- 索书号与书目记录号：导入的 45 万册馆藏唯一的精确检索入口就是这两个字段 -->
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
          <select
            id="admin-book-location"
            v-model="bookForm.location_id"
            class="form-select"
            :disabled="locationsLoading"
          >
            <option :value="null">未指定位置</option>
            <option v-for="location in locations" :key="location.id" :value="location.id">
              {{ locationLabel(location) }}
            </option>
          </select>
          <p v-if="locationsError" class="form-hint location-hint" role="status">
            <span>{{ locationsError }}</span>
            <button type="button" class="btn btn-secondary btn-sm" @click="fetchLocations">重试</button>
          </p>
        </div>
      </div>
      <p v-if="bookError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ bookError }}</span>
        </span>
      </p>
      <template #footer>
        <button class="btn btn-secondary" :disabled="bookSaving" @click="requestCloseBook">取消</button>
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
      @close="requestCloseUser"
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
        <button class="btn btn-secondary" :disabled="userSaving" @click="requestCloseUser">取消</button>
        <button
          class="btn btn-primary"
          :disabled="
            (!editingUser &&
              (!userForm.username ||
                userForm.username.length < 3 ||
                !userForm.password ||
                userForm.password.length < 6)) ||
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
      :tone="confirmDialog?.tone || 'neutral'"
      :confirm-label="confirmDialog?.confirmLabel || '确认'"
      @confirm="runConfirm"
      @cancel="confirmDialog = null"
    />
  </div>
</template>

<style scoped>
.location-hint {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.admin-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/** tab 栏 */
.admin-tabs {
  width: fit-content;
  max-width: 100%;
  margin-bottom: var(--space-5);
  overflow-x: auto;
  scrollbar-width: none;
}

.admin-tabs::-webkit-scrollbar {
  display: none;
}

/** 概览 */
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
  font-size: var(--text-display-sm);
  font-weight: 400;
  color: var(--color-text);
}

.stat-label {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-top: var(--space-1);
}

/** 共用 */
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

@media (max-width: 767px) {
  .form-row {
    grid-template-columns: 1fr;
  }
}
</style>
