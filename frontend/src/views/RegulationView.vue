<script setup>
import { ref, computed, onMounted } from 'vue'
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
import SelectMenu from '../components/common/SelectMenu.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { getApiError } from '../utils/error'

const authStore = useAuthStore()

const regulations = ref([])
const total = ref(0)
const loading = ref(false)
const error = ref(null)
const notice = ref(null)
const query = ref('')
const category = ref('')
const selectedReg = ref(null)
const selectedIds = ref(new Set())
const showBatchDeleteConfirm = ref(false)
const batchDeleting = ref(false)
const batchReindexing = ref(false)

const isAllSelected = computed(
  () => regulations.value.length > 0 && regulations.value.every((r) => selectedIds.value.has(r.id)),
)
const selectMode = computed(() => selectedIds.value.size > 0)

function toggleSelectAll() {
  if (isAllSelected.value) {
    selectedIds.value = new Set()
  } else {
    selectedIds.value = new Set(regulations.value.map((r) => r.id))
  }
}

function toggleSelect(id) {
  const next = new Set(selectedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedIds.value = next
}

function clearSelection() {
  selectedIds.value = new Set()
}

const categoryOptions = computed(() => {
  const cats = new Set(regulations.value.map((r) => r.category).filter(Boolean))
  const list = [...cats].sort()
  return [{ value: '', label: '全部分类' }, ...list.map((c) => ({ value: c, label: c }))]
})

// Form state
const showForm = ref(false)
const editingReg = ref(null)
const formError = ref('')
const formSaving = ref(false)

// Delete confirm state
const reindexing = ref(false)
const indexingIds = ref(new Set())
const showDeleteConfirm = ref(false)
const deletingReg = ref(null)

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题' },
  {
    key: 'category',
    label: '分类',
    type: 'text',
    placeholder: '请输入或选择分类（支持自定义）',
    options: [
      { value: '借阅规则', label: '借阅规则' },
      { value: '行为规范', label: '行为规范' },
      { value: '开放时间', label: '开放时间' },
      { value: '会员制度', label: '会员制度' },
    ],
  },
  { key: 'effective_date', label: '生效日期', type: 'date' },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入规章内容' },
]

onMounted(() => {
  doSearch()
})

async function doSearch() {
  loading.value = true
  error.value = null
  clearSelection()
  try {
    const data = await searchRegulations({ q: query.value, category: category.value, size: 20 })
    regulations.value = data.items
    total.value = data.total
  } catch (e) {
    error.value = getApiError(e, '搜索失败')
  } finally {
    loading.value = false
  }
}

function getErrorMessage(e, fallback) {
  return getApiError(e, fallback)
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
    formError.value = getApiError(e, '保存失败')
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
    error.value = getApiError(e, '删除失败')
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

async function handleBatchDelete() {
  batchDeleting.value = true
  const ids = [...selectedIds.value]
  const results = await Promise.allSettled(ids.map((id) => deleteRegulation(id)))
  const ok = results.filter((r) => r.status === 'fulfilled').length
  const fail = results.filter((r) => r.status === 'rejected').length
  showBatchDeleteConfirm.value = false
  clearSelection()
  doSearch()
  if (fail > 0) showNotice('error', `删除完成：成功 ${ok} 条，失败 ${fail} 条`)
  else showNotice('success', `已删除 ${ok} 条`)
  batchDeleting.value = false
}

async function handleBatchReindex() {
  batchReindexing.value = true
  clearNotice()
  const ids = [...selectedIds.value]
  const results = await Promise.allSettled(ids.map((id) => reindexRegulation(id)))
  const ok = results.filter((r) => r.status === 'fulfilled').length
  const fail = results.filter((r) => r.status === 'rejected').length
  clearSelection()
  doSearch()
  if (fail > 0) showNotice('error', `索引完成：成功 ${ok} 条，失败 ${fail} 条`)
  else showNotice('success', `已重建 ${ok} 条索引`)
  batchReindexing.value = false
}

async function handleReindexOne(reg) {
  clearNotice()
  error.value = null
  indexingIds.value.add(reg.id)
  try {
    await reindexRegulation(reg.id)
    reg.is_vectorized = true
    showNotice('success', `「${reg.title}」索引重建成功`)
  } catch (e) {
    showNotice('error', `「${reg.title}」索引重建失败：${getErrorMessage(e, '重建索引失败')}`)
  } finally {
    indexingIds.value.delete(reg.id)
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
      <SelectMenu
        v-model="category"
        :options="categoryOptions"
        placeholder="全部分类"
        @update:model-value="doSearch"
      />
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

    <!-- Batch bar -->
    <div
      v-if="authStore.isAdmin && selectMode"
      class="notice-banner"
      style="background: var(--color-surface); border: 1px solid var(--color-primary); margin-bottom: 8px"
    >
      <div style="display: flex; align-items: center; gap: 8px">
        <input id="reg-batch-select-all" type="checkbox" :checked="isAllSelected" @change="toggleSelectAll" />
        <label for="reg-batch-select-all" style="font-size: var(--text-sm); cursor: pointer">全选</label>
        <span style="font-size: var(--text-sm); margin-left: 8px"
          >已选 <b>{{ selectedIds.size }}</b> 项</span
        >
      </div>
      <div style="display: flex; gap: 8px">
        <button class="btn btn-sm btn-secondary" :disabled="batchReindexing" @click="handleBatchReindex">
          <span v-if="batchReindexing" class="btn-spinner-sm"></span>
          {{ batchReindexing ? '索引中...' : '批量索引' }}
        </button>
        <button class="btn btn-sm btn-ghost-danger" @click="showBatchDeleteConfirm = true">批量删除</button>
        <button class="btn btn-sm btn-ghost" @click="clearSelection">取消</button>
      </div>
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

    <div v-else class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th v-if="authStore.isAdmin" style="width: 40px; text-align: center">
              <input type="checkbox" :checked="isAllSelected" @change="toggleSelectAll" />
            </th>
            <th>标题</th>
            <th>分类</th>
            <th v-if="authStore.isAdmin">状态</th>
            <th>生效日期</th>
            <th v-if="authStore.isAdmin">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="reg in regulations"
            :key="reg.id"
            style="cursor: pointer"
            class="hover-row"
            @click="selectedReg = reg"
          >
            <td v-if="authStore.isAdmin" style="text-align: center" @click.stop>
              <input type="checkbox" :checked="selectedIds.has(reg.id)" @change="toggleSelect(reg.id)" />
            </td>
            <td class="td-title" :title="reg.title">{{ reg.title }}</td>
            <td>
              <span class="badge badge-info">{{ reg.category || '未分类' }}</span>
            </td>
            <td v-if="authStore.isAdmin">
              <span v-if="reg.is_vectorized" class="badge badge-success">已索引</span>
              <span v-else class="badge badge-warning">未索引</span>
            </td>
            <td>{{ reg.effective_date || '—' }}</td>
            <td v-if="authStore.isAdmin" class="td-actions" @click.stop>
              <button
                v-if="!reg.is_vectorized"
                class="btn btn-sm btn-primary"
                :disabled="indexingIds.has(reg.id)"
                @click.stop="handleReindexOne(reg)"
              >
                <span v-if="indexingIds.has(reg.id)" class="btn-spinner-sm"></span>
                {{ indexingIds.has(reg.id) ? '索引中...' : '索引' }}
              </button>
              <button class="btn btn-sm btn-secondary" @click.stop="openEditForm(reg)">编辑</button>
              <button class="btn btn-sm btn-ghost-danger" @click.stop="handleDeleteClick(reg)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedReg" class="modal-overlay" @click.self="selectedReg = null">
        <div class="modal-panel" style="max-width: 700px">
          <h2 style="font-size: var(--text-xl); margin-bottom: 4px">{{ selectedReg.title }}</h2>
          <span class="badge badge-info" style="margin-bottom: 16px; display: inline-block">
            {{ selectedReg.category || '未分类' }}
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
    <ConfirmDialog
      :show="showBatchDeleteConfirm"
      title="批量删除确认"
      :message="`确定要删除选中的 ${selectedIds.size} 条规章吗？此操作不可恢复。`"
      @confirm="handleBatchDelete"
      @cancel="showBatchDeleteConfirm = false"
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

.filter-select {
  width: auto;
  min-width: 120px;
}

.search-bar .select-menu {
  width: auto;
  min-width: 130px;
}

.hover-row:hover {
  background: var(--color-surface-hover);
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
}

.btn-spinner-sm {
  display: inline-block;
  width: 10px;
  height: 10px;
  border: 1.5px solid currentColor;
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
  vertical-align: middle;
  margin-right: 3px;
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
