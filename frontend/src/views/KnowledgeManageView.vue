<script setup>
import { onMounted, ref } from 'vue'
import { useKnowledgeStore } from '../stores/knowledge'
import { useAuthStore } from '../stores/auth'
import AdminFormModal from '../components/common/AdminFormModal.vue'
import PdfUploadDialog from '../components/knowledge/PdfUploadDialog.vue'
import WechatImportDialog from '../components/knowledge/WechatImportDialog.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'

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

const sourceLabels = { manual: '手动', pdf: 'PDF', wechat: '公众号' }

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题' },
  {
    key: 'category',
    label: '分类',
    type: 'select',
    options: [
      { value: 'general', label: '通用' },
      { value: 'faq', label: '常见问答' },
      { value: 'announcement', label: '公告' },
      { value: 'regulation', label: '规章制度' },
    ],
  },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入内容' },
]

onMounted(() => loadEntries())

function loadEntries() {
  return store.fetchEntries({
    page: 1,
    size: 50,
    q: query.value,
    category: categoryFilter.value,
    source: sourceFilter.value,
  })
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
    formError.value = e.response?.data?.detail || e.message || '保存失败'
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
    loadEntries()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除失败'
  }
}

async function handlePdfUpload(file, category, refine, refineProvider, apiKey) {
  uploadingPdf.value = true
  try {
    await store.uploadPdf(file, category, refine, refineProvider, apiKey)
    showPdfUpload.value = false
    loadEntries()
    // Poll until background processing completes
    let pollCount = 0
    const poll = setInterval(async () => {
      await loadEntries()
      pollCount++
      const pending = store.entries.some((e) => e.source === 'pdf' && !e.content)
      if (!pending || pollCount > 20) clearInterval(poll)
    }, 3000)
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || 'PDF上传失败'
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
    error.value = e.response?.data?.detail || e.message || '微信导入失败'
  }
}

async function handleReindexEntry(entry) {
  clearNotice()
  error.value = ''
  try {
    await store.reindexEntry(entry.id)
    entry.is_vectorized = true
    showNotice('success', `「${entry.title}」索引重建成功`)
  } catch (e) {
    showNotice('error', `「${entry.title}」索引重建失败：${getErrorMessage(e, '重建索引失败')}`)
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
    <div class="page-toolbar">
      <div class="filters">
        <input
          v-model="query"
          class="form-input search-input"
          placeholder="搜索知识库..."
          @keydown.enter="loadEntries"
        />
        <select v-model="categoryFilter" class="form-select" style="width: auto" @change="loadEntries">
          <option value="">全部分类</option>
          <option value="general">通用</option>
          <option value="faq">常见问答</option>
          <option value="announcement">公告</option>
          <option value="regulation">规章制度</option>
        </select>
        <select v-model="sourceFilter" class="form-select" style="width: auto" @change="loadEntries">
          <option value="">全部来源</option>
          <option value="manual">手动</option>
          <option value="pdf">PDF</option>
          <option value="wechat">公众号</option>
        </select>
        <span class="total-hint">共 {{ store.total }} 条</span>
      </div>
      <div v-if="authStore.isAdmin" class="actions">
        <button class="btn btn-secondary btn-sm" :disabled="reindexing" @click="handleReindexAll">
          <span v-if="reindexing" class="btn-spinner"></span>
          {{ reindexing ? '索引中...' : '重建索引' }}
        </button>
        <button class="btn btn-secondary btn-sm" @click="showWechatImport = true">导入公众号</button>
        <button class="btn btn-secondary btn-sm" @click="showPdfUpload = true">上传 PDF</button>
        <button class="btn btn-primary btn-sm" @click="handleNew">+ 新建条目</button>
      </div>
    </div>

    <div v-if="error" class="error-banner">
      <span>{{ error }}</span>
      <button class="btn btn-ghost" @click="error = ''">✕</button>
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

    <!-- States -->
    <div v-if="store.loading" class="status-msg">加载中...</div>
    <div v-else-if="store.entries.length === 0" class="empty-state">
      <AppIcon name="file-text" :size="40" />
      <p>暂无知识库条目</p>
    </div>

    <!-- Card list -->
    <div v-else class="card-list">
      <div v-for="entry in store.entries" :key="entry.id" class="admin-card" @click="selectedEntry = entry">
        <div class="card-header">
          <h3>{{ entry.title }}</h3>
          <span class="badge badge-info">{{ entry.category || '未分类' }}</span>
          <span v-if="entry.is_vectorized" class="badge badge-success">已索引</span>
          <span v-else-if="!entry.content" class="badge processing-badge">处理中</span>
          <span v-else class="badge badge-warning">未索引</span>
          <span class="badge source-badge">{{ sourceLabels[entry.source] || entry.source }}</span>
        </div>
        <p class="card-preview">
          {{ entry.content?.slice(0, 200) }}{{ entry.content?.length > 200 ? '...' : '' }}
        </p>
        <div class="card-footer">
          <span>{{ new Date(entry.created_at).toLocaleDateString('zh-CN') }}</span>
          <div v-if="authStore.isAdmin" class="card-actions">
            <button
              v-if="!entry.is_vectorized && entry.content"
              class="act-btn"
              @click.stop="handleReindexEntry(entry)"
            >
              索引
            </button>
            <button class="act-btn" @click.stop="handleEdit(entry)">编辑</button>
            <button class="act-btn act-del" @click.stop="handleDeleteClick(entry)">删除</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedEntry" class="modal-overlay" @click.self="selectedEntry = null">
        <div class="modal-panel" style="max-width: 700px">
          <h2>{{ selectedEntry.title }}</h2>
          <div style="display: flex; gap: 6px; margin-bottom: var(--space-4)">
            <span class="badge badge-info">{{ selectedEntry.category || '未分类' }}</span>
            <span class="badge source-badge">{{
              sourceLabels[selectedEntry.source] || selectedEntry.source
            }}</span>
            <span v-if="selectedEntry.is_vectorized" class="badge badge-success">已索引</span>
            <span v-else-if="!selectedEntry.content" class="badge processing-badge">处理中</span>
            <span v-else class="badge badge-warning">未索引</span>
          </div>
          <div class="detail-content">{{ selectedEntry.content }}</div>
          <div class="modal-actions">
            <span style="color: var(--color-text-muted); font-size: var(--text-sm)">
              {{ new Date(selectedEntry.created_at).toLocaleDateString('zh-CN') }}
            </span>
            <div v-if="authStore.isAdmin" style="display: flex; gap: var(--space-2)">
              <button
                class="btn btn-secondary btn-sm"
                @click="((selectedEntry = null), handleEdit(selectedEntry))"
              >
                编辑
              </button>
            </div>
            <button class="btn btn-secondary btn-sm" @click="selectedEntry = null">关闭</button>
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
  </div>
</template>

<style scoped>
.knowledge-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.filters {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.search-input {
  width: 200px;
}
.total-hint {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  white-space: nowrap;
}
.actions {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px var(--space-4);
  background: var(--color-error-bg);
  color: var(--color-error);
  font-size: var(--text-sm);
  border-radius: var(--radius-md);
}

/* Cards */
.card-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.admin-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  cursor: pointer;
  transition: box-shadow var(--transition-fast);
}
.admin-card:hover {
  box-shadow: var(--shadow-md);
}

.card-header {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}
.card-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-badge {
  background: var(--color-bg);
  color: var(--color-text-secondary);
}
.processing-badge {
  background: var(--color-warning-bg);
  color: var(--color-warning);
  animation: pulse 1.2s ease-in-out infinite;
}

.card-preview {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.card-footer {
  margin-top: var(--space-3);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

/* Hover-reveal actions */
.card-actions {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.15s;
}
.admin-card:hover .card-actions {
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

.btn-del {
  color: var(--color-error);
}
.btn-del:hover {
  background: var(--color-error-bg);
}

/* Detail modal */
.detail-content {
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

@media (max-width: 767px) {
  .page-toolbar {
    flex-direction: column;
    align-items: stretch;
  }
  .actions {
    justify-content: flex-end;
  }
  .search-input {
    width: 100%;
  }
  .card-actions {
    flex-direction: row;
    padding: var(--space-2) var(--space-4);
    border-left: none;
    border-top: 1px solid var(--color-border);
    border-radius: 0 0 var(--radius-lg) var(--radius-lg) 0;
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
