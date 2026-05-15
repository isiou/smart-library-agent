<script setup>
import { ref, onMounted } from 'vue'
import { useAuthStore } from '../stores/auth'
import {
  searchRegulations,
  createRegulation,
  updateRegulation,
  deleteRegulation,
  reindexRegulation,
  reindexAllRegulations,
} from '../api/regulations'
import AdminFormModal from '../components/common/AdminFormModal.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'

const authStore = useAuthStore()

const regulations = ref([])
const total = ref(0)
const loading = ref(false)
const error = ref(null)
const notice = ref(null)
const query = ref('')
const category = ref('')
const selectedReg = ref(null)

// Form state
const showForm = ref(false)
const editingReg = ref(null)
const formError = ref('')
const formSaving = ref(false)

// Delete confirm state
const reindexing = ref(false)
const showDeleteConfirm = ref(false)
const deletingReg = ref(null)

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题' },
  {
    key: 'category',
    label: '分类',
    type: 'select',
    options: [
      { value: 'borrowing', label: '借阅规则' },
      { value: 'conduct', label: '行为规范' },
      { value: 'hours', label: '开放时间' },
      { value: 'membership', label: '会员制度' },
    ],
  },
  { key: 'effective_date', label: '生效日期', type: 'date' },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入规章内容' },
]

const categories = ['', 'borrowing', 'conduct', 'hours', 'membership']
const categoryLabels = {
  '': '全部分类',
  borrowing: '借阅规则',
  conduct: '行为规范',
  hours: '开放时间',
  membership: '会员制度',
}

onMounted(() => {
  doSearch()
})

async function doSearch() {
  loading.value = true
  error.value = null
  try {
    const data = await searchRegulations({ q: query.value, category: category.value, size: 20 })
    regulations.value = data.items
    total.value = data.total
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '搜索失败'
  } finally {
    loading.value = false
  }
}

function getErrorMessage(e, fallback) {
  return e.response?.data?.detail || e.message || fallback
}

function showNotice(type, message) {
  notice.value = { type, message }
}

function clearNotice() {
  notice.value = null
}

function showReindexAllNotice(result) {
  const total = result?.total ?? 0
  const indexed = result?.indexed ?? 0
  const errorCount = Array.isArray(result?.errors) ? result.errors.length : Number(result?.errors || 0)
  if (errorCount > 0) {
    showNotice('error', `索引重建完成，成功 ${indexed}/${total} 条，失败 ${errorCount} 条`)
  } else {
    showNotice('success', `索引重建成功，共处理 ${indexed}/${total} 条`)
  }
}

// --- Admin: Form handlers ---

function openNewForm() {
  editingReg.value = null
  formError.value = ''
  showForm.value = true
}

function openEditForm(reg) {
  editingReg.value = reg
  formError.value = ''
  showForm.value = true
}

function openEditFromDetail(reg) {
  selectedReg.value = null
  openEditForm(reg)
}

async function handleSave(data) {
  formSaving.value = true
  formError.value = ''
  try {
    const body = { ...data }
    if (!body.effective_date) body.effective_date = null
    if (editingReg.value) {
      await updateRegulation(editingReg.value.id, body)
    } else {
      await createRegulation(body)
    }
    showForm.value = false
    doSearch()
  } catch (e) {
    formError.value = e.response?.data?.detail || e.message || '保存失败'
  } finally {
    formSaving.value = false
  }
}

function handleDeleteClick(reg) {
  deletingReg.value = reg
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (!deletingReg.value) return
  const deletedId = deletingReg.value.id
  try {
    await deleteRegulation(deletedId)
    showDeleteConfirm.value = false
    if (selectedReg.value?.id === deletedId) selectedReg.value = null
    deletingReg.value = null
    doSearch()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除失败'
  }
}

async function handleReindexAll() {
  reindexing.value = true
  clearNotice()
  error.value = null
  try {
    const result = await reindexAllRegulations()
    showReindexAllNotice(result)
    await doSearch()
  } catch (e) {
    showNotice('error', `重建索引失败：${getErrorMessage(e, '重建索引失败')}`)
  } finally {
    reindexing.value = false
  }
}

async function handleReindexOne(reg) {
  clearNotice()
  error.value = null
  try {
    await reindexRegulation(reg.id)
    reg.is_vectorized = true
    showNotice('success', `「${reg.title}」索引重建成功`)
  } catch (e) {
    showNotice('error', `「${reg.title}」索引重建失败：${getErrorMessage(e, '重建索引失败')}`)
  }
}
</script>

<template>
  <div class="regulation-page">
    <div class="search-bar">
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        placeholder="搜索规章制度..."
        @keydown.enter="doSearch"
      />
      <select v-model="category" class="form-select" style="width: auto">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn btn-primary" @click="doSearch">搜索</button>
      <button v-if="authStore.isAdmin" class="btn btn-secondary" @click="openNewForm">+ 新建规章</button>
      <button
        v-if="authStore.isAdmin"
        class="btn btn-secondary"
        :disabled="reindexing"
        @click="handleReindexAll"
      >
        <span v-if="reindexing" class="btn-spinner"></span>
        {{ reindexing ? '索引中...' : '重建索引' }}
      </button>
    </div>

    <div
      v-if="notice"
      class="notice-banner"
      :class="notice.type"
      :role="notice.type === 'error' ? 'alert' : 'status'"
    >
      <span>{{ notice.message }}</span>
      <button class="btn btn-ghost notice-close" aria-label="关闭提示" @click="clearNotice">
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <div v-if="loading" class="status-msg">搜索中...</div>
    <div v-else-if="error" class="status-msg error">
      <span>{{ error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="doSearch">重试</button>
    </div>
    <div v-else-if="regulations.length === 0" class="empty-state">
      <AppIcon name="clipboard-list" :size="40" />
      <p>未找到相关规章制度</p>
    </div>

    <div v-else class="reg-list">
      <div v-for="reg in regulations" :key="reg.id" class="reg-card" @click="selectedReg = reg">
        <div class="reg-header">
          <h3>{{ reg.title }}</h3>
          <span class="badge badge-info">{{ categoryLabels[reg.category] || reg.category }}</span>
          <span v-if="reg.is_vectorized" class="badge badge-success">已索引</span>
          <span v-else class="badge badge-warning">未索引</span>
        </div>
        <p class="reg-preview">
          {{ reg.content?.slice(0, 200) }}{{ reg.content?.length > 200 ? '...' : '' }}
        </p>
        <div class="reg-footer">
          <span class="card-meta" v-if="reg.effective_date">生效: {{ reg.effective_date }}</span>
          <span class="card-meta" v-else></span>
          <div v-if="authStore.isAdmin" class="card-actions">
            <button v-if="!reg.is_vectorized" class="act-btn" @click.stop="handleReindexOne(reg)">
              索引
            </button>
            <button class="act-btn" @click.stop="openEditForm(reg)">编辑</button>
            <button class="act-btn act-del" @click.stop="handleDeleteClick(reg)">删除</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedReg" class="modal-overlay" @click.self="selectedReg = null">
        <div class="modal-panel" style="max-width: 700px">
          <h2 style="font-size: var(--text-xl); margin-bottom: 4px">{{ selectedReg.title }}</h2>
          <span class="badge badge-info" style="margin-bottom: 16px; display: inline-block">
            {{ categoryLabels[selectedReg.category] || selectedReg.category }}
          </span>
          <div class="reg-content">{{ selectedReg.content }}</div>
          <div class="modal-actions">
            <span
              v-if="selectedReg.effective_date"
              style="color: var(--color-text-muted); font-size: var(--text-sm)"
            >
              生效日期: {{ selectedReg.effective_date }}
            </span>
            <div class="modal-btns">
              <button
                v-if="authStore.isAdmin"
                class="btn btn-secondary"
                @click="openEditFromDetail(selectedReg)"
              >
                编辑
              </button>
              <button class="btn btn-secondary" @click="selectedReg = null">关闭</button>
            </div>
          </div>
        </div>
      </div>
    </teleport>

    <!-- Modals -->
    <AdminFormModal
      :show="showForm"
      :title="editingReg ? '编辑规章' : '新建规章'"
      :fields="formFields"
      :initial-data="editingReg || {}"
      :loading="formSaving"
      :error="formError"
      @close="showForm = false"
      @save="handleSave"
    />

    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除确认"
      :message="`确定要删除「${deletingReg?.title}」吗？此操作不可恢复。`"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
  </div>
</template>

<style scoped>
.regulation-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.search-bar {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.search-input {
  flex: 1;
  min-width: 200px;
}

.reg-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

/* Cards — identical to KnowledgeManageView */
.reg-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  cursor: pointer;
  transition: box-shadow var(--transition-fast);
}
.reg-card:hover {
  box-shadow: var(--shadow-md);
}

.reg-header {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}
.reg-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reg-preview {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
}

.reg-footer {
  margin-top: var(--space-3);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}
.card-meta {
  flex-shrink: 0;
}

/* Hover-reveal actions */
.card-actions {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.15s;
}
.reg-card:hover .card-actions {
  opacity: 1;
}

.act-btn {
  padding: 2px 8px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: all var(--transition-fast);
}
.act-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}
.act-del:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.reg-content {
  font-size: var(--text-base);
  line-height: 1.8;
  white-space: pre-wrap;
  margin: var(--space-4) 0;
  color: var(--color-text);
}

.modal-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}
.modal-btns {
  display: flex;
  gap: var(--space-2);
}

@media (max-width: 767px) {
  .search-bar {
    flex-direction: column;
  }
  .search-bar .btn {
    width: 100%;
  }
  .card-actions {
    flex-direction: row;
    padding: var(--space-2) var(--space-4);
    border-left: none;
    border-top: 1px solid var(--color-border);
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
  }
}
.btn-spinner {
  display: inline-block;
  width: 12px;
  height: 12px;
  border: 2px solid currentColor;
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
  vertical-align: middle;
  margin-right: 4px;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
