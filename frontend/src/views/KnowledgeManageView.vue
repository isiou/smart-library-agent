<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useKnowledgeStore } from '../stores/knowledge'
import { useAuthStore } from '../stores/auth'
import AdminFormModal from '../components/common/AdminFormModal.vue'
import SelectMenu from '../components/common/SelectMenu.vue'
import PdfUploadDialog from '../components/knowledge/PdfUploadDialog.vue'
import WechatImportDialog from '../components/knowledge/WechatImportDialog.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { getApiError } from '../utils/error'

const store = useKnowledgeStore()
const authStore = useAuthStore()

const showForm = ref(false)
const showPdfUpload = ref(false)
const uploadingPdf = ref(false)
const showWechatImport = ref(false)
const reindexing = ref(false)
const showDeleteConfirm = ref(false)
const selectedEntry = ref(null)
const editingEntry = ref(null)
const deletingEntry = ref(null)
const error = ref('')
const notice = ref(null)
const formSaving = ref(false)
const formError = ref('')

const query = ref('')
const categoryFilter = ref('')
const sourceFilter = ref('')
const page = ref(1)

const PS_KEY = 'knowledge_page_size'
const pageSize = ref(parseInt(localStorage.getItem(PS_KEY), 10) || 25)
watch(pageSize, (v) => localStorage.setItem(PS_KEY, String(v)))

const totalPages = computed(() => Math.max(1, Math.ceil(store.total / pageSize.value)))

const selectedIds = ref(new Set())
const isAllSelected = computed(
  () => store.entries.length > 0 && store.entries.every((e) => selectedIds.value.has(e.id)),
)
const showBatchDeleteConfirm = ref(false)
const batchDeleting = ref(false)
const batchReindexing = ref(false)
const indexingIds = ref(new Set())
const selectMode = computed(() => selectedIds.value.size > 0)

function toggleSelectAll() {
  if (isAllSelected.value) {
    selectedIds.value = new Set()
  } else {
    selectedIds.value = new Set(store.entries.map((e) => e.id))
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

function onPageSizeChange() {
  page.value = 1
  clearSelection()
  loadEntries()
}

const sourceLabels = { manual: '手动', pdf: 'PDF', wechat: '公众号' }

const categoryOptions = computed(() => {
  const cats = new Set(store.entries.map((e) => e.category).filter(Boolean))
  const list = [...cats].sort()
  return [{ value: '', label: '全部分类' }, ...list.map((c) => ({ value: c, label: c }))]
})

const sourceOptions = [
  { value: '', label: '全部来源' },
  { value: 'manual', label: '手动' },
  { value: 'pdf', label: 'PDF' },
  { value: 'wechat', label: '公众号' },
]

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题' },
  {
    key: 'category',
    label: '分类',
    type: 'text',
    placeholder: '请输入或选择分类（支持自定义）',
    options: [
      { value: '通用', label: '通用' },
      { value: '常见问答', label: '常见问答' },
      { value: '公告', label: '公告' },
      { value: '规章制度', label: '规章制度' },
    ],
  },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入内容' },
]

onMounted(() => loadEntries())

function loadEntries() {
  return store.fetchEntries({
    page: page.value,
    size: pageSize.value,
    q: query.value,
    category: categoryFilter.value,
    source: sourceFilter.value,
  })
}

function onFilterChange() {
  page.value = 1
  clearSelection()
  loadEntries()
}
function goToPage(p) {
  page.value = p
  clearSelection()
  loadEntries()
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
  if (errorCount > 0) showNotice('error', `索引重建完成，成功 ${indexed}/${total} 条，失败 ${errorCount} 条`)
  else showNotice('success', `索引重建成功，共处理 ${indexed}/${total} 条`)
}

function handleNew() {
  editingEntry.value = null
  formError.value = ''
  showForm.value = true
}
function handleEdit(entry) {
  editingEntry.value = entry
  formError.value = ''
  showForm.value = true
}

function editAndClearSelection(entry) {
  selectedEntry.value = null
  handleEdit(entry)
}

function fmtDateSafe(dateStr) {
  if (!dateStr) return '—'
  try {
    const d = new Date(dateStr)
    if (isNaN(d.getTime())) return '—'
    return d.toLocaleDateString('zh-CN')
  } catch {
    return '—'
  }
}

async function handleSave(data) {
  formSaving.value = true
  formError.value = ''
  try {
    if (editingEntry.value) {
      await store.updateEntry(editingEntry.value.id, data)
    } else {
      await store.createEntry({ ...data, source: 'manual' })
    }
    showForm.value = false
    loadEntries()
  } catch (e) {
    formError.value = getApiError(e, '保存失败')
  } finally {
    formSaving.value = false
  }
}

function handleDeleteClick(entry) {
  deletingEntry.value = entry
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (!deletingEntry.value) return
  try {
    const deletedId = deletingEntry.value.id
    await store.deleteEntry(deletedId)
    showDeleteConfirm.value = false
    if (selectedEntry.value?.id === deletedId) selectedEntry.value = null
    deletingEntry.value = null
    clearSelection()
    loadEntries()
  } catch (e) {
    error.value = getApiError(e, '删除失败')
  }
}

async function handleBatchDelete() {
  batchDeleting.value = true
  const ids = [...selectedIds.value]
  const results = await Promise.allSettled(ids.map((id) => store.deleteEntry(id)))
  const ok = results.filter((r) => r.status === 'fulfilled').length
  const fail = results.filter((r) => r.status === 'rejected').length
  showBatchDeleteConfirm.value = false
  clearSelection()
  loadEntries()
  if (fail > 0) showNotice('error', `删除完成：成功 ${ok} 条，失败 ${fail} 条`)
  else showNotice('success', `已删除 ${ok} 条`)
  batchDeleting.value = false
}

async function handleBatchReindex() {
  batchReindexing.value = true
  clearNotice()
  const ids = [...selectedIds.value]
  const results = await Promise.allSettled(ids.map((id) => store.reindexEntry(id)))
  const ok = results.filter((r) => r.status === 'fulfilled').length
  const fail = results.filter((r) => r.status === 'rejected').length
  clearSelection()
  loadEntries()
  if (fail > 0) showNotice('error', `索引完成：成功 ${ok} 条，失败 ${fail} 条`)
  else showNotice('success', `已重建 ${ok} 条索引`)
  batchReindexing.value = false
}

const pdfPollInterval = ref(null)

onUnmounted(() => {
  if (pdfPollInterval.value) {
    clearInterval(pdfPollInterval.value)
    pdfPollInterval.value = null
  }
})

async function handlePdfUpload(file, category, refine, refineProvider, apiKey) {
  uploadingPdf.value = true
  try {
    await store.uploadPdf(file, category, refine, refineProvider, apiKey)
    showPdfUpload.value = false
    loadEntries()
    let pollCount = 0
    if (pdfPollInterval.value) clearInterval(pdfPollInterval.value)
    pdfPollInterval.value = setInterval(async () => {
      await loadEntries()
      pollCount++
      const pending = store.entries.some((e) => e.source === 'pdf' && !e.content)
      if (!pending || pollCount > 20) {
        clearInterval(pdfPollInterval.value)
        pdfPollInterval.value = null
      }
    }, 3000)
  } catch (e) {
    error.value = getApiError(e, 'PDF上传失败')
  } finally {
    uploadingPdf.value = false
  }
}

async function handleWechatImport(data) {
  try {
    await store.importWechat(data)
    showWechatImport.value = false
    loadEntries()
  } catch (e) {
    error.value = getApiError(e, '微信导入失败')
  }
}

async function handleReindexEntry(entry) {
  clearNotice()
  error.value = ''
  indexingIds.value.add(entry.id)
  try {
    await store.reindexEntry(entry.id)
    entry.is_vectorized = true
    showNotice('success', `「${entry.title}」索引重建成功`)
  } catch (e) {
    showNotice('error', `「${entry.title}」索引重建失败：${getErrorMessage(e, '重建索引失败')}`)
  } finally {
    indexingIds.value.delete(entry.id)
  }
}

async function handleReindexAll() {
  reindexing.value = true
  clearNotice()
  error.value = ''
  try {
    const result = await store.reindexAll()
    showReindexAllNotice(result)
    await loadEntries()
  } catch (e) {
    showNotice('error', `全部重建索引失败：${getErrorMessage(e, '全部重建索引失败')}`)
  } finally {
    reindexing.value = false
  }
}
</script>

<template>
  <div class="knowledge-page">
    <!-- Toolbar -->
    <div class="search-bar">
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        placeholder="搜索标题或内容..."
        @keydown.enter="onFilterChange"
      />
      <SelectMenu
        v-model="categoryFilter"
        :options="categoryOptions"
        placeholder="全部分类"
        @update:model-value="onFilterChange"
      />
      <SelectMenu
        v-model="sourceFilter"
        :options="sourceOptions"
        placeholder="全部来源"
        @update:model-value="onFilterChange"
      />

      <div v-if="authStore.isAdmin" class="toolbar-actions">
        <button class="btn btn-secondary" :disabled="reindexing" @click="handleReindexAll">
          <span v-if="reindexing" class="btn-spinner"></span>
          {{ reindexing ? '重建中...' : '重建索引' }}
        </button>
        <button class="btn btn-secondary" @click="showWechatImport = true">导入公众号</button>
        <button class="btn btn-secondary" @click="showPdfUpload = true">上传 PDF</button>
        <button class="btn btn-primary" @click="handleNew">+ 新建条目</button>
      </div>
    </div>

    <!-- Batch bar -->
    <div
      v-if="authStore.isAdmin && selectMode"
      class="notice-banner"
      style="background: var(--color-surface); border: 1px solid var(--color-primary); margin-bottom: 8px"
    >
      <div style="display: flex; align-items: center; gap: 8px">
        <input id="batch-select-all" type="checkbox" :checked="isAllSelected" @change="toggleSelectAll" />
        <label for="batch-select-all" style="font-size: var(--text-sm); cursor: pointer">全选</label>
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

    <!-- Notice / Error -->
    <div v-if="error" class="notice-banner error">
      <span>{{ error }}</span>
      <button class="btn btn-ghost notice-close" @click="error = ''">
        <AppIcon name="x" :size="14" />
      </button>
    </div>
    <div v-if="notice" class="notice-banner" :class="notice.type === 'error' ? 'error' : 'success'">
      <span>{{ notice.message }}</span>
      <button class="btn btn-ghost notice-close" @click="clearNotice">
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <!-- Loading / Empty -->
    <div v-if="store.loading" class="status-msg">加载中...</div>
    <div v-else-if="store.entries.length === 0" class="empty-state">
      <AppIcon name="file-text" :size="36" />
      <p>暂无知识库条目</p>
      <p style="font-size: var(--text-sm); opacity: 0.6; margin-top: 4px">
        点击「新建条目」或「上传 PDF」添加内容
      </p>
    </div>

    <!-- Card list -->
    <div v-else class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th v-if="authStore.isAdmin" style="width: 40px; text-align: center">
              <input type="checkbox" :checked="isAllSelected" @change="toggleSelectAll" />
            </th>
            <th>标题</th>
            <th>分类</th>
            <th>来源</th>
            <th>状态</th>
            <th>创建时间</th>
            <th v-if="authStore.isAdmin">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="entry in store.entries"
            :key="entry.id"
            style="cursor: pointer"
            class="hover-row"
            @click="selectedEntry = entry"
          >
            <td v-if="authStore.isAdmin" style="text-align: center" @click.stop>
              <input type="checkbox" :checked="selectedIds.has(entry.id)" @change="toggleSelect(entry.id)" />
            </td>
            <td class="td-title" :title="entry.title">{{ entry.title }}</td>
            <td>
              <span class="badge badge-info">{{ entry.category || '未分类' }}</span>
            </td>
            <td>
              <span class="badge badge-info">{{ sourceLabels[entry.source] || entry.source }}</span>
            </td>
            <td>
              <span v-if="entry.is_vectorized" class="badge badge-success">已索引</span>
              <span v-else-if="!entry.content" class="badge badge-info">处理中</span>
              <span v-else class="badge badge-warning">未索引</span>
            </td>
            <td>{{ fmtDateSafe(entry.created_at) }}</td>
            <td v-if="authStore.isAdmin" class="td-actions" @click.stop>
              <button
                v-if="!entry.is_vectorized && entry.content"
                class="btn btn-sm btn-primary"
                :disabled="indexingIds.has(entry.id)"
                @click.stop="handleReindexEntry(entry)"
              >
                <span v-if="indexingIds.has(entry.id)" class="btn-spinner-sm"></span>
                {{ indexingIds.has(entry.id) ? '索引中...' : '索引' }}
              </button>
              <button class="btn btn-sm btn-secondary" @click.stop="handleEdit(entry)">编辑</button>
              <button class="btn btn-sm btn-ghost-danger" @click.stop="handleDeleteClick(entry)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Pagination -->
    <div v-if="store.total > 0" class="pager">
      <div style="display: flex; align-items: center; gap: 8px">
        <select
          v-model="pageSize"
          class="form-select"
          style="width: auto; padding: 4px 28px 4px 8px; font-size: var(--text-sm); min-height: unset"
          @change="onPageSizeChange"
        >
          <option :value="10">10 条/页</option>
          <option :value="25">25 条/页</option>
          <option :value="50">50 条/页</option>
          <option :value="100">100 条/页</option>
        </select>
        <span style="font-size: var(--text-sm); color: var(--color-text-muted)">共 {{ store.total }} 条</span>
      </div>
      <div v-if="totalPages > 1" style="display: flex; align-items: center; gap: 8px">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="goToPage(page - 1)">上一页</button>
        <span style="font-size: var(--text-sm); color: var(--color-text-muted)">
          {{ page }} / {{ totalPages }}
        </span>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="goToPage(page + 1)">
          下一页
        </button>
      </div>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedEntry" class="modal-overlay" @click.self="selectedEntry = null">
        <div
          class="modal-panel"
          style="max-width: 700px; display: flex; flex-direction: column; max-height: 85vh"
        >
          <h2 style="font-size: var(--text-xl); margin-bottom: 4px">{{ selectedEntry.title }}</h2>
          <div style="display: flex; gap: 6px; margin-bottom: 16px; flex-wrap: wrap">
            <span class="badge badge-info">{{ selectedEntry.category || '未分类' }}</span>
            <span class="badge badge-info">{{
              sourceLabels[selectedEntry.source] || selectedEntry.source
            }}</span>
            <span v-if="selectedEntry.is_vectorized" class="badge badge-success">已索引</span>
            <span v-else-if="!selectedEntry.content" class="badge badge-info">处理中</span>
            <span v-else class="badge badge-warning">未索引</span>
          </div>
          <div
            style="
              font-size: var(--text-base);
              line-height: 1.8;
              white-space: pre-wrap;
              color: var(--color-text);
              overflow-y: auto;
              flex: 1;
              margin-bottom: 16px;
            "
          >
            {{ selectedEntry.content }}
          </div>
          <div
            style="
              display: flex;
              justify-content: space-between;
              align-items: center;
              padding-top: var(--space-4);
              border-top: 1px solid var(--color-border);
              flex-shrink: 0;
            "
          >
            <span style="color: var(--color-text-muted); font-size: var(--text-sm)">
              创建日期: {{ fmtDateSafe(selectedEntry.created_at) }}
            </span>
            <div style="display: flex; gap: var(--space-2)">
              <button
                v-if="authStore.isAdmin"
                class="btn btn-secondary"
                @click="editAndClearSelection(selectedEntry)"
              >
                编辑
              </button>
              <button class="btn btn-secondary" @click="selectedEntry = null">关闭</button>
            </div>
          </div>
        </div>
      </div>
    </teleport>

    <!-- Modals -->
    <AdminFormModal
      :show="showForm"
      :title="editingEntry ? '编辑条目' : '新建条目'"
      :fields="formFields"
      :initial-data="editingEntry || {}"
      :loading="formSaving"
      :error="formError"
      @close="showForm = false"
      @save="handleSave"
    />
    <PdfUploadDialog
      :show="showPdfUpload"
      :uploading="uploadingPdf"
      @close="showPdfUpload = false"
      @upload="handlePdfUpload"
    />
    <WechatImportDialog
      :show="showWechatImport"
      @close="showWechatImport = false"
      @import="handleWechatImport"
    />
    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除确认"
      :message="`确定要删除「${deletingEntry?.title}」吗？此操作不可恢复。`"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
    <ConfirmDialog
      :show="showBatchDeleteConfirm"
      title="批量删除确认"
      :message="`确定要删除选中的 ${selectedIds.size} 个条目吗？此操作不可恢复。`"
      @confirm="handleBatchDelete"
      @cancel="showBatchDeleteConfirm = false"
    />
  </div>
</template>

<style scoped>
.knowledge-page {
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

.toolbar-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-left: auto;
}

.hover-row:hover {
  background: var(--color-surface-hover);
}

@media (max-width: 767px) {
  .search-bar {
    flex-direction: column;
  }
  .toolbar-actions {
    margin-left: 0;
    width: 100%;
  }
  .toolbar-actions .btn {
    flex: 1;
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
