<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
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

const jumpPage = ref('')

function doJumpPage() {
  const p = parseInt(jumpPage.value, 10)
  if (p >= 1 && p <= totalPages.value) {
    goToPage(p)
  }
  jumpPage.value = ''
}

function onPageSizeChange() {
  page.value = 1
  clearSelection()
  loadEntries()
}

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
    clearSelection()
    loadEntries()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除失败'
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
  <div class="km-root">
    <!-- Toolbar -->
    <div class="km-bar">
      <div class="km-bar-left">
        <div class="km-search-wrap">
          <AppIcon name="search" :size="15" class="km-search-icon" />
          <input
            v-model="query"
            class="km-search"
            placeholder="搜索标题或内容..."
            @keydown.enter="onFilterChange"
          />
        </div>
        <select v-model="categoryFilter" class="km-select" @change="onFilterChange">
          <option value="">全部分类</option>
          <option value="general">通用</option>
          <option value="faq">常见问答</option>
          <option value="announcement">公告</option>
          <option value="regulation">规章制度</option>
        </select>
        <select v-model="sourceFilter" class="km-select" @change="onFilterChange">
          <option value="">全部来源</option>
          <option value="manual">手动</option>
          <option value="pdf">PDF</option>
          <option value="wechat">公众号</option>
        </select>
      </div>
      <div v-if="authStore.isAdmin" class="km-bar-right">
        <button class="km-btn km-btn-ghost" :disabled="reindexing" @click="handleReindexAll">
          <span v-if="reindexing" class="spinner"></span>
          <AppIcon v-else name="refresh-cw" :size="14" />
          {{ reindexing ? '重建中...' : '重建索引' }}
        </button>
        <button class="km-btn km-btn-ghost" @click="showWechatImport = true">
          <AppIcon name="link" :size="14" /> 导入公众号
        </button>
        <button class="km-btn km-btn-ghost" @click="showPdfUpload = true">
          <AppIcon name="upload" :size="14" /> 上传 PDF
        </button>
        <button class="km-btn km-btn-primary" @click="handleNew">
          <AppIcon name="plus" :size="14" /> 新建条目
        </button>
      </div>
    </div>

    <!-- Batch bar -->
    <transition name="slide-down">
      <div v-if="authStore.isAdmin && selectMode" class="km-batch">
        <div class="km-batch-left">
          <button class="km-chip" @click="toggleSelectAll">
            <span class="km-chip-dot" :class="{ on: isAllSelected }">
              <AppIcon v-if="isAllSelected" name="check" :size="10" />
            </span>
            {{ isAllSelected ? '取消全选' : '全选' }}
          </button>
          <span class="km-batch-n"
            >已选 <b>{{ selectedIds.size }}</b> 项</span
          >
        </div>
        <div class="km-batch-right">
          <button
            class="km-btn km-btn-ghost km-btn-sm"
            :disabled="batchReindexing"
            @click="handleBatchReindex"
          >
            <AppIcon name="refresh-cw" :size="13" /> 批量索引
          </button>
          <button class="km-btn km-btn-danger-text km-btn-sm" @click="showBatchDeleteConfirm = true">
            <AppIcon name="trash-2" :size="13" /> 批量删除
          </button>
          <button class="km-btn km-btn-ghost km-btn-sm" @click="clearSelection">取消</button>
        </div>
      </div>
    </transition>

    <!-- Notice / Error -->
    <div v-if="error" class="km-notice km-notice-err">
      <span>{{ error }}</span>
      <button class="km-notice-close" @click="error = ''">
        <AppIcon name="x" :size="14" />
      </button>
    </div>
    <div v-if="notice" class="km-notice" :class="notice.type === 'error' ? 'km-notice-err' : 'km-notice-ok'">
      <span>{{ notice.message }}</span>
      <button class="km-notice-close" @click="clearNotice">
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <!-- Loading / Empty -->
    <div v-if="store.loading" class="km-status">加载中...</div>
    <div v-else-if="store.entries.length === 0" class="km-empty">
      <AppIcon name="file-text" :size="36" />
      <p>暂无知识库条目</p>
      <p class="km-empty-hint">点击「新建条目」或「上传 PDF」添加内容</p>
    </div>

    <!-- Card list -->
    <div v-else class="km-cards">
      <article
        v-for="entry in store.entries"
        :key="entry.id"
        class="km-card"
        :class="{ 'is-selected': selectedIds.has(entry.id) }"
        @click="selectedEntry = entry"
      >
        <div class="km-card-inner">
          <!-- top row: check + title + tags -->
          <div class="km-card-row1">
            <span
              v-if="authStore.isAdmin"
              class="km-card-check"
              :class="{ on: selectedIds.has(entry.id) }"
              @click.stop="toggleSelect(entry.id)"
            >
              <AppIcon v-if="selectedIds.has(entry.id)" name="check" :size="11" />
            </span>
            <h3 class="km-card-title">{{ entry.title }}</h3>
            <div class="km-card-tags">
              <span class="km-tag km-tag-cat">{{ entry.category || '未分类' }}</span>
              <span v-if="entry.is_vectorized" class="km-tag km-tag-ok">已索引</span>
              <span v-else-if="!entry.content" class="km-tag km-tag-busy">处理中</span>
              <span v-else class="km-tag km-tag-warn">未索引</span>
              <span class="km-tag km-tag-src">{{ sourceLabels[entry.source] || entry.source }}</span>
            </div>
          </div>
          <!-- middle: description -->
          <p class="km-card-desc">
            {{ entry.content?.slice(0, 300) }}{{ entry.content?.length > 300 ? '…' : '' }}
          </p>
          <!-- bottom row: date left, actions right -->
          <div class="km-card-row3">
            <span class="km-card-date">{{ fmtDateSafe(entry.created_at) }}</span>
            <div v-if="authStore.isAdmin" class="km-card-acts">
              <button
                v-if="!entry.is_vectorized && entry.content"
                class="km-card-act"
                @click.stop="handleReindexEntry(entry)"
              >
                索引
              </button>
              <button class="km-card-act" @click.stop="handleEdit(entry)">编辑</button>
              <button class="km-card-act is-del" @click.stop="handleDeleteClick(entry)">删除</button>
            </div>
          </div>
        </div>
      </article>
    </div>

    <!-- Pagination -->
    <div class="km-pager" :class="{ visible: store.total > 0 }">
      <div class="km-pager-left">
        <select v-model="pageSize" class="km-select km-select-sm" @change="onPageSizeChange">
          <option :value="10">10 条/页</option>
          <option :value="25">25 条/页</option>
          <option :value="50">50 条/页</option>
          <option :value="100">100 条/页</option>
        </select>
      </div>
      <div v-if="totalPages > 1" class="km-pager-mid">
        <button class="km-btn km-btn-ghost km-btn-sm" :disabled="page <= 1" @click="goToPage(page - 1)">
          上一页
        </button>
        <span class="km-pager-pages">
          <input
            v-model="jumpPage"
            class="km-pager-jump"
            :placeholder="String(page)"
            @keydown.enter="doJumpPage"
          />
          <span class="km-pager-of">/ {{ totalPages }}</span>
        </span>
        <button
          class="km-btn km-btn-ghost km-btn-sm"
          :disabled="page >= totalPages"
          @click="goToPage(page + 1)"
        >
          下一页
        </button>
      </div>
      <span class="km-pager-total">共 {{ store.total }} 条</span>
    </div>

    <!-- Detail modal -->
    <teleport to="body">
      <div v-if="selectedEntry" class="km-modal-bg" @click.self="selectedEntry = null">
        <div class="km-modal">
          <h2 class="km-modal-title">{{ selectedEntry.title }}</h2>
          <div class="km-modal-tags">
            <span class="km-tag km-tag-cat">{{ selectedEntry.category || '未分类' }}</span>
            <span class="km-tag km-tag-src">{{
              sourceLabels[selectedEntry.source] || selectedEntry.source
            }}</span>
            <span v-if="selectedEntry.is_vectorized" class="km-tag km-tag-ok">已索引</span>
            <span v-else-if="!selectedEntry.content" class="km-tag km-tag-busy">处理中</span>
            <span v-else class="km-tag km-tag-warn">未索引</span>
          </div>
          <pre class="km-modal-text">{{ selectedEntry.content }}</pre>
          <div class="km-modal-foot">
            <span class="km-modal-date">{{ fmtDateSafe(selectedEntry.created_at) }}</span>
            <div class="km-modal-acts">
              <button
                v-if="authStore.isAdmin"
                class="km-btn km-btn-ghost km-btn-sm"
                @click="editAndClearSelection(selectedEntry)"
              >
                编辑
              </button>
              <button class="km-btn km-btn-ghost km-btn-sm" @click="selectedEntry = null">关闭</button>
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
/* ========================================
   Root & shared tokens
   ======================================== */
.km-root {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.km-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 14px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition:
    background 0.15s,
    border-color 0.15s,
    box-shadow 0.15s;
  white-space: nowrap;
}

.km-btn:hover {
  background: var(--color-surface-hover);
}

.km-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.km-btn-ghost {
  border-color: transparent;
  background: transparent;
}

.km-btn-ghost:hover {
  background: var(--color-surface-hover);
  border-color: var(--color-border);
}

.km-btn-primary {
  background: var(--color-primary);
  border-color: transparent;
  color: #fff;
}

.km-btn-primary:hover {
  background: var(--color-primary-hover);
}

.km-btn-danger-text {
  border-color: transparent;
  background: transparent;
  color: var(--color-error);
}

.km-btn-danger-text:hover {
  background: var(--color-error-bg);
}

.km-btn-sm {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 6px;
}

.km-select {
  padding: 7px 28px 7px 10px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: 13px;
  cursor: pointer;
  appearance: none;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M0 0l5 6 5-6z' fill='%23999'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: right 10px center;
}

.km-select-sm {
  padding: 3px 24px 3px 8px;
  font-size: 12px;
  border-radius: 6px;
}

.spinner {
  width: 14px;
  height: 14px;
  border: 2px solid currentColor;
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
}

/* ========================================
   Top bar
   ======================================== */
.km-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.km-bar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.km-bar-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.km-search-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.km-search-icon {
  position: absolute;
  left: 10px;
  color: var(--color-text-muted);
  pointer-events: none;
}

.km-search {
  width: 220px;
  padding: 7px 10px 7px 32px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
  color: var(--color-text);
  font-size: 13px;
  outline: none;
  transition: border-color 0.15s;
}

.km-search:focus {
  border-color: var(--color-primary);
}

/* ========================================
   Batch bar
   ======================================== */
.km-batch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-primary);
  border-radius: 12px;
  box-shadow:
    0 2px 4px var(--color-primary-ring),
    0 6px 16px var(--color-primary-ring);
}

.km-batch-left,
.km-batch-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.km-batch-n {
  font-size: 13px;
  color: var(--color-text);
}

.km-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px 4px 6px;
  border: none;
  border-radius: 16px;
  background: var(--color-bg);
  font-size: 12px;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: background 0.15s;
}

.km-chip:hover {
  background: var(--color-surface-hover);
}

.km-chip-dot {
  width: 18px;
  height: 18px;
  border-radius: 5px;
  border: 1.5px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.18s ease;
  color: #fff;
  background: transparent;
}

.km-chip-dot.on {
  background: var(--color-primary);
  border-color: var(--color-primary);
}

.slide-down-enter-active,
.slide-down-leave-active {
  transition: all 0.2s ease;
}

.slide-down-enter-from,
.slide-down-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* ========================================
   Notices
   ======================================== */
.km-notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 14px;
  border-radius: 8px;
  font-size: 13px;
}

.km-notice-ok {
  background: #ecfdf5;
  color: #065f46;
  border: 1px solid #a7f3d0;
}

.km-notice-err {
  background: var(--color-error-bg);
  color: var(--color-error);
  border: 1px solid #fecaca;
}

.km-notice-close {
  border: none;
  background: none;
  cursor: pointer;
  color: inherit;
  opacity: 0.6;
  padding: 2px;
}

.km-notice-close:hover {
  opacity: 1;
}

/* ========================================
   States
   ======================================== */
.km-status,
.km-empty {
  text-align: center;
  padding: 48px 0;
  color: var(--color-text-muted);
}

.km-empty p {
  margin: 8px 0 0;
  font-size: 14px;
}

.km-empty-hint {
  font-size: 12px !important;
  opacity: 0.6;
}

/* ========================================
   Cards
   ======================================== */
.km-cards {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.km-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.2s ease;
  box-shadow:
    0 1px 2px rgba(0, 0, 0, 0.04),
    0 2px 6px rgba(0, 0, 0, 0.03);
}

.km-card:hover {
  border-color: #c4c4d0;
  box-shadow:
    0 2px 4px rgba(0, 0, 0, 0.06),
    0 6px 16px rgba(0, 0, 0, 0.06);
  transform: translateY(-1px);
}

.km-card.is-selected {
  border-color: var(--color-primary);
  box-shadow:
    0 0 0 1px var(--color-primary),
    0 4px 12px var(--color-primary-ring);
}

.km-card-inner {
  padding: 16px 18px;
}

/* row 1: check + title + tags */
.km-card-row1 {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 8px;
}

.km-card-check {
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  margin-top: 2px;
  border: 1.5px solid var(--color-border);
  border-radius: 5px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.18s ease;
  color: #fff;
  background: transparent;
}

.km-card:hover .km-card-check {
  border-color: var(--color-text-muted);
}

.km-card-check.on {
  background: var(--color-primary);
  border-color: var(--color-primary);
}

.km-card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  margin: 0;
  flex: 1;
  min-width: 0;
  line-height: 1.4;
}

.km-card-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  flex-wrap: wrap;
  justify-content: flex-end;
}

/* row 2: description */
.km-card-desc {
  font-size: 13px;
  color: var(--color-text-secondary);
  line-height: 1.65;
  margin: 0 0 10px 30px;
  /* 30px left to align with title (20px check + 10px gap) */
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* row 3: date + actions */
.km-card-row3 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-left: 30px;
}

.km-card-date {
  font-size: 12px;
  color: #9ca3af;
}

.km-card-acts {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.15s;
}

.km-card:hover .km-card-acts {
  opacity: 1;
}

.km-card-act {
  padding: 3px 10px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text-muted);
  font-size: 12px;
  cursor: pointer;
  transition: all 0.12s;
}

.km-card-act:hover {
  background: var(--color-surface-hover);
  border-color: var(--color-border);
  color: var(--color-text);
}

.km-card-act.is-del:hover {
  background: var(--color-error-bg);
  border-color: #fecaca;
  color: var(--color-error);
}

/* tags */
.km-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
  letter-spacing: 0.01em;
}

.km-tag-cat {
  background: var(--color-bg);
  color: var(--color-text-muted);
}

.km-tag-src {
  background: var(--color-bg);
  color: var(--color-text-muted);
}

.km-tag-ok {
  background: var(--color-success-bg);
  color: var(--color-success);
}

.km-tag-warn {
  background: var(--color-warning-bg);
  color: var(--color-warning);
}

.km-tag-busy {
  background: var(--color-info-bg);
  color: var(--color-info);
  animation: pulse 1.2s ease-in-out infinite;
}

/* ========================================
   Pagination
   ======================================== */
.km-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0;
  opacity: 0;
  transition: opacity 0.2s;
}

.km-pager.visible {
  opacity: 1;
}

.km-pager-left,
.km-pager-mid {
  display: flex;
  align-items: center;
  gap: 8px;
}

.km-pager-pages {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 13px;
  color: var(--color-text-muted);
}

.km-pager-jump {
  width: 44px;
  padding: 4px 6px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  text-align: center;
  font-size: 13px;
  color: var(--color-text);
  background: var(--color-surface);
  outline: none;
}

.km-pager-jump:focus {
  border-color: var(--color-primary);
}

.km-pager-of {
  white-space: nowrap;
}

.km-pager-total {
  font-size: 12px;
  color: var(--color-text-muted);
  white-space: nowrap;
}

/* ========================================
   Detail modal
   ======================================== */
.km-modal-bg {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.3);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 24px;
}

.km-modal {
  background: var(--color-surface);
  border-radius: 12px;
  max-width: 680px;
  width: 100%;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
  padding: 24px;
  box-shadow: 0 16px 48px rgba(0, 0, 0, 0.15);
}

.km-modal-title {
  font-size: 18px;
  font-weight: 700;
  margin: 0 0 12px;
}

.km-modal-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.km-modal-text {
  font-size: 14px;
  line-height: 1.75;
  color: var(--color-text);
  white-space: pre-wrap;
  overflow-y: auto;
  flex: 1;
  margin: 0;
  font-family: inherit;
}

.km-modal-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--color-border);
}

.km-modal-date {
  font-size: 12px;
  color: var(--color-text-muted);
}

.km-modal-acts {
  display: flex;
  gap: 6px;
}

/* ========================================
   Misc
   ======================================== */
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }

  50% {
    opacity: 0.55;
  }
}

@media (max-width: 767px) {
  .km-bar {
    flex-direction: column;
    align-items: stretch;
  }

  .km-bar-right {
    justify-content: flex-end;
  }

  .km-search {
    width: 100%;
  }

  .km-card-row1 {
    flex-wrap: wrap;
  }

  .km-card-tags {
    justify-content: flex-start;
  }

  .km-card-desc {
    margin-left: 0;
  }

  .km-card-row3 {
    margin-left: 0;
  }

  .km-card-acts {
    opacity: 1;
  }
}
</style>
