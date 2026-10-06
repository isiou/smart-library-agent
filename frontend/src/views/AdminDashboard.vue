<script setup>
import { ref, onMounted } from 'vue'
import client from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'

const error = ref(null)

const activeTab = ref('stats')

const tabs = [
  { key: 'stats', label: '概览' },
  { key: 'books', label: '图书管理' },
  { key: 'users', label: '用户管理' },
  { key: 'borrowing', label: '借阅管理' },
]

// --- Stats ---
const stats = ref(null)
const statsLoading = ref(false)

async function fetchStats() {
  statsLoading.value = true
  try {
    const { data } = await client.get('/admin/stats')
    stats.value = data
  } catch {
    /* ignore */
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

// --- Books ---
const books = ref([])
const booksLoading = ref(false)
const showBookDialog = ref(false)
const editingBook = ref(null)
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

async function fetchBooks() {
  booksLoading.value = true
  try {
    const { data } = await client.get('/admin/books')
    books.value = data
  } catch {
    /* ignore */
  } finally {
    booksLoading.value = false
  }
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
  showBookDialog.value = true
}

async function saveBook() {
  error.value = null
  try {
    const payload = { ...bookForm.value }
    if (!payload.location_id) delete payload.location_id
    if (editingBook.value) {
      await client.put(`/admin/books/${editingBook.value.id}`, payload)
    } else {
      await client.post('/admin/books', payload)
    }
    showBookDialog.value = false
    await fetchBooks()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '保存图书失败'
  }
}

// Confirm dialog state
const confirmShow = ref(false)
const confirmMessage = ref('')
const confirmAction = ref(null)

function showConfirm(msg, action) {
  confirmMessage.value = msg
  confirmAction.value = action
  confirmShow.value = true
}

function handleConfirm() {
  if (confirmAction.value) confirmAction.value()
  confirmShow.value = false
}

async function deleteBook(book) {
  showConfirm(`确定删除《${book.title}》？`, async () => {
    error.value = null
    try {
      await client.delete(`/admin/books/${book.id}`)
      await fetchBooks()
    } catch (e) {
      error.value = e.response?.data?.detail || e.message || '删除失败'
    }
  })
}

// --- Users ---
const users = ref([])
const usersLoading = ref(false)
const showUserDialog = ref(false)
const editingUser = ref(null)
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
const newPassword = ref('')
const showPwdDialog = ref(false)

async function fetchUsers() {
  usersLoading.value = true
  try {
    const { data } = await client.get('/admin/users')
    users.value = data
  } catch {
    /* ignore */
  } finally {
    usersLoading.value = false
  }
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
  showUserDialog.value = true
}

async function saveUser() {
  error.value = null
  try {
    if (editingUser.value) {
      await client.put(`/admin/users/${editingUser.value.id}`, {
        full_name: userForm.value.full_name || null,
        role: userForm.value.role,
        department: userForm.value.department || null,
        major: userForm.value.major || null,
        grade: userForm.value.grade || null,
      })
    } else {
      await client.post('/admin/users', userForm.value)
    }
    showUserDialog.value = false
    await fetchUsers()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '保存用户失败'
  }
}

function openPwdDialog(user) {
  resetPwdUserId.value = user.id
  newPassword.value = ''
  showPwdDialog.value = true
}

async function resetPassword() {
  error.value = null
  try {
    await client.post(`/admin/users/${resetPwdUserId.value}/reset-password`, {
      new_password: newPassword.value,
    })
    showPwdDialog.value = false
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '重置密码失败'
  }
}

// --- Borrowing ---
const records = ref([])
const recordsLoading = ref(false)

async function fetchRecords() {
  recordsLoading.value = true
  try {
    const { data } = await client.get('/admin/borrowing')
    records.value = data
  } catch {
    /* ignore */
  } finally {
    recordsLoading.value = false
  }
}

async function returnBook(id) {
  showConfirm('确认归还？', async () => {
    error.value = null
    try {
      await client.post(`/admin/borrowing/${id}/return`)
      await fetchRecords()
    } catch (e) {
      error.value = e.response?.data?.detail || e.message || '归还失败'
    }
  })
}

function statusLabel(s) {
  return { borrowed: '借阅中', returned: '已归还', returned_late: '逾期归还', overdue: '已逾期' }[s] || s
}

function statusBadge(s) {
  return (
    {
      borrowed: 'badge-info',
      returned: 'badge-success',
      returned_late: 'badge-warning',
      overdue: 'badge-error',
    }[s] || ''
  )
}

function fmtDate(d) {
  return d ? d.slice(0, 10) : '—'
}

// --- Tab switching ---
function switchTab(key) {
  activeTab.value = key
  if (key === 'stats' && !stats.value) fetchStats()
  if (key === 'books' && books.value.length === 0) fetchBooks()
  if (key === 'users' && users.value.length === 0) fetchUsers()
  if (key === 'borrowing' && records.value.length === 0) fetchRecords()
}

onMounted(fetchStats)
</script>

<template>
  <div class="admin-page">
    <!-- Error alert -->
    <div v-if="error" class="alert alert-error">
      <span>{{ error }}</span>
      <button class="btn btn-ghost btn-sm" @click="error = null">&times;</button>
    </div>
    <!-- Tab bar -->
    <div class="tab-bar">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="tab-btn"
        :class="{ active: activeTab === tab.key }"
        @click="switchTab(tab.key)"
      >
        {{ tab.label }}
      </button>
    </div>

    <!-- ===== Stats ===== -->
    <div v-if="activeTab === 'stats'">
      <div v-if="statsLoading" class="status-msg">加载中...</div>
      <div v-else-if="stats" class="stats-grid">
        <div v-for="card in statCards" :key="card.key" class="stat-card">
          <AppIcon :name="card.icon" :size="28" class="stat-icon" />
          <div class="stat-value">{{ stats[card.key] || 0 }}</div>
          <div class="stat-label">{{ card.label }}</div>
        </div>
      </div>
    </div>

    <!-- ===== Books ===== -->
    <div v-if="activeTab === 'books'">
      <div class="tab-header">
        <button class="btn btn-primary" @click="openBookDialog(null)">+ 新增图书</button>
      </div>
      <div v-if="booksLoading" class="status-msg">加载中...</div>
      <div v-else-if="books.length === 0" class="empty-state">
        <AppIcon name="book-open" :size="36" />
        <p>暂无图书</p>
      </div>
      <div v-else class="table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>书名</th>
              <th>作者</th>
              <th>分类</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in books" :key="b.id">
              <td class="td-title">{{ b.title }}</td>
              <td>{{ b.author || '—' }}</td>
              <td>{{ b.category || '—' }}</td>
              <td>
                <span
                  class="badge"
                  :class="
                    b.status === 'available'
                      ? 'badge-success'
                      : b.status === 'borrowed'
                        ? 'badge-info'
                        : 'badge-warning'
                  "
                  >{{
                    b.status === 'available' ? '可借' : b.status === 'borrowed' ? '已借出' : '已预约'
                  }}</span
                >
              </td>
              <td class="td-actions">
                <button class="btn btn-sm btn-secondary" @click="openBookDialog(b)">编辑</button>
                <button class="btn btn-sm btn-ghost-danger" @click="deleteBook(b)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== Users ===== -->
    <div v-if="activeTab === 'users'">
      <div class="tab-header">
        <button class="btn btn-primary" @click="openUserDialog(null)">+ 新增用户</button>
      </div>
      <div v-if="usersLoading" class="status-msg">加载中...</div>
      <div v-else-if="users.length === 0" class="empty-state">
        <AppIcon name="user" :size="36" />
        <p>暂无用户</p>
      </div>
      <div v-else class="table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>用户名</th>
              <th>姓名</th>
              <th>角色</th>
              <th>院系</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in users" :key="u.id">
              <td>{{ u.username }}</td>
              <td>{{ u.full_name || '—' }}</td>
              <td>
                <span class="badge" :class="u.role === 'admin' ? 'badge-warning' : 'badge-info'">{{
                  u.role === 'admin' ? '管理员' : '学生'
                }}</span>
              </td>
              <td>{{ u.department || '—' }}</td>
              <td class="td-actions">
                <button class="btn btn-sm btn-secondary" @click="openUserDialog(u)">编辑</button>
                <button class="btn btn-sm btn-ghost" @click="openPwdDialog(u)">重置密码</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== Borrowing ===== -->
    <div v-if="activeTab === 'borrowing'">
      <div v-if="recordsLoading" class="status-msg">加载中...</div>
      <div v-else-if="records.length === 0" class="empty-state">
        <AppIcon name="file-text" :size="36" />
        <p>暂无借阅记录</p>
      </div>
      <div v-else class="table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>借阅人</th>
              <th>书名</th>
              <th>借阅日期</th>
              <th>到期日期</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in records" :key="r.id">
              <td>{{ r.user_name || '—' }}</td>
              <td class="td-title">{{ r.book_title }}</td>
              <td>{{ fmtDate(r.borrowed_at) }}</td>
              <td>{{ r.due_date }}</td>
              <td>
                <span class="badge" :class="statusBadge(r.status)">{{ statusLabel(r.status) }}</span>
              </td>
              <td class="td-actions">
                <button
                  v-if="r.status === 'borrowed'"
                  class="btn btn-sm btn-primary"
                  @click="returnBook(r.id)"
                >
                  确认归还
                </button>
                <span v-else class="text-muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== Book Dialog ===== -->
    <div v-if="showBookDialog" class="modal-overlay" @click.self="showBookDialog = false">
      <div class="modal-panel dialog-panel">
        <h3>{{ editingBook ? '编辑图书' : '新增图书' }}</h3>
        <div class="form-group">
          <label>书名 *</label>
          <input v-model="bookForm.title" class="form-input" />
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>作者</label>
            <input v-model="bookForm.author" class="form-input" />
          </div>
          <div class="form-group">
            <label>ISBN</label>
            <input v-model="bookForm.isbn" class="form-input" />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>出版社</label>
            <input v-model="bookForm.publisher" class="form-input" />
          </div>
          <div class="form-group">
            <label>分类</label>
            <input v-model="bookForm.category" class="form-input" />
          </div>
        </div>
        <!--
          索书号与书目记录号：导入的 45 万册馆藏唯一的精确检索入口就是这两个字段。
          表单里缺了它们，管理端新增的书就永远搜不到 —— 演示「新增书 → 按编号查」
          这条链路时会断在这里。
        -->
        <div class="form-row">
          <div class="form-group">
            <label>索书号</label>
            <input v-model="bookForm.call_no" class="form-input" placeholder="如 I247.5/628.99" />
          </div>
          <div class="form-group">
            <label>书目记录号</label>
            <input v-model="bookForm.marc_no" class="form-input" placeholder="如 M00001234（需唯一）" />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>状态</label>
            <select v-model="bookForm.status" class="form-select">
              <option value="available">可借</option>
              <option value="borrowed">已借出</option>
              <option value="reserved">已预约</option>
            </select>
          </div>
          <div class="form-group">
            <label>位置 ID</label>
            <input v-model.number="bookForm.location_id" type="number" class="form-input" />
          </div>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-secondary" @click="showBookDialog = false">取消</button>
          <button class="btn btn-primary" :disabled="!bookForm.title" @click="saveBook">保存</button>
        </div>
      </div>
    </div>

    <!-- ===== User Dialog ===== -->
    <div v-if="showUserDialog" class="modal-overlay" @click.self="showUserDialog = false">
      <div class="modal-panel dialog-panel">
        <h3>{{ editingUser ? '编辑用户' : '新增用户' }}</h3>
        <div v-if="!editingUser" class="form-row">
          <div class="form-group">
            <label>用户名 *</label>
            <input v-model="userForm.username" class="form-input" />
          </div>
          <div class="form-group">
            <label>密码 *</label>
            <input v-model="userForm.password" type="password" class="form-input" />
          </div>
        </div>
        <div class="form-group">
          <label>姓名</label>
          <input v-model="userForm.full_name" class="form-input" />
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>角色</label>
            <select v-model="userForm.role" class="form-select">
              <option value="student">学生</option>
              <option value="admin">管理员</option>
            </select>
          </div>
          <div class="form-group">
            <label>院系</label>
            <input v-model="userForm.department" class="form-input" />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>专业</label>
            <input v-model="userForm.major" class="form-input" />
          </div>
          <div class="form-group">
            <label>年级</label>
            <input v-model="userForm.grade" class="form-input" />
          </div>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-secondary" @click="showUserDialog = false">取消</button>
          <button
            class="btn btn-primary"
            :disabled="!editingUser && (!userForm.username || !userForm.password)"
            @click="saveUser"
          >
            保存
          </button>
        </div>
      </div>
    </div>

    <!-- ===== Reset Password Dialog ===== -->
    <div v-if="showPwdDialog" class="modal-overlay" @click.self="showPwdDialog = false">
      <div class="modal-panel dialog-panel">
        <h3>重置密码</h3>
        <div class="form-group">
          <label>新密码</label>
          <input v-model="newPassword" type="text" class="form-input" />
        </div>
        <div class="dialog-actions">
          <button class="btn btn-secondary" @click="showPwdDialog = false">取消</button>
          <button class="btn btn-primary" :disabled="!newPassword" @click="resetPassword">确认重置</button>
        </div>
      </div>
    </div>

    <!-- Confirm Dialog -->
    <ConfirmDialog
      :show="confirmShow"
      :message="confirmMessage"
      @confirm="handleConfirm"
      @cancel="confirmShow = false"
    />
  </div>
</template>

<style scoped>
.admin-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* Tab bar */
.tab-bar {
  display: flex;
  gap: 0;
  border-bottom: 2px solid var(--color-border);
}
.tab-btn {
  padding: 8px 20px;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  font-weight: 500;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -2px;
  transition: all var(--transition-fast);
}
.tab-btn:hover {
  color: var(--color-text);
}
.tab-btn.active {
  color: var(--color-primary);
  border-bottom-color: var(--color-primary);
}

/* Stats */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: var(--space-4);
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
  color: var(--color-primary);
}
.stat-value {
  font-size: var(--text-3xl);
  font-weight: 700;
  color: var(--color-text);
}
.stat-label {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-top: var(--space-1);
}

/* Shared */
.tab-header {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--space-3);
}
.table-wrap {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow-x: auto;
}
.admin-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-sm);
}
.admin-table th,
.admin-table td {
  padding: 10px var(--space-4);
  text-align: left;
  white-space: nowrap;
}
.admin-table th {
  background: var(--color-bg);
  color: var(--color-text-muted);
  font-weight: 600;
  border-bottom: 1px solid var(--color-border);
}
.admin-table td {
  border-bottom: 1px solid var(--color-border-light);
}
.admin-table tr:last-child td {
  border-bottom: none;
}
.td-title {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.td-actions {
  display: flex;
  gap: 6px;
}
.text-muted {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

/* Dialogs */
.modal-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay-bg);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.dialog-panel {
  width: 480px;
  max-width: 90vw;
  padding: var(--space-6);
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
}
.dialog-panel h3 {
  font-size: var(--text-lg);
  font-weight: 600;
  margin-bottom: var(--space-4);
}
.form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}
.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}

@media (max-width: 767px) {
  .stats-grid {
    grid-template-columns: repeat(2, 1fr);
  }
  .form-row {
    grid-template-columns: 1fr;
  }
  .dialog-panel {
    width: 95vw;
    padding: var(--space-4);
  }
}
</style>
