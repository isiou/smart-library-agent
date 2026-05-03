<script setup>
import { onMounted, ref } from 'vue'
import { useKnowledgeStore } from '../stores/knowledge'
import EntryTable from '../components/knowledge/EntryTable.vue'
import EntryForm from '../components/knowledge/EntryForm.vue'
import PdfUploadDialog from '../components/knowledge/PdfUploadDialog.vue'
import WechatImportDialog from '../components/knowledge/WechatImportDialog.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'

const store = useKnowledgeStore()

const showForm = ref(false)
const showPdfUpload = ref(false)
const showWechatImport = ref(false)
const showDeleteConfirm = ref(false)
const editingEntry = ref(null)
const deletingEntry = ref(null)

const page = ref(1)
const categoryFilter = ref('')
const sourceFilter = ref('')
const error = ref('')

onMounted(() => {
  loadEntries()
})

function loadEntries() {
  store.fetchEntries({
    page: page.value,
    size: 20,
    category: categoryFilter.value,
    source: sourceFilter.value,
  })
}

function handleNew() {
  editingEntry.value = null
  showForm.value = true
}

function handleEdit(entry) {
  editingEntry.value = entry
  showForm.value = true
}

async function handleSave(data) {
  try {
    if (editingEntry.value) {
      await store.updateEntry(editingEntry.value.id, data)
    } else {
      await store.createEntry({ ...data, source: 'manual' })
    }
    showForm.value = false
    loadEntries()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '保存失败'
  }
}

function handleDeleteClick(entry) {
  deletingEntry.value = entry
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (!deletingEntry.value) return
  try {
    await store.deleteEntry(deletingEntry.value.id)
    showDeleteConfirm.value = false
    deletingEntry.value = null
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除失败'
  }
}

async function handlePdfUpload(file, category) {
  try {
    await store.uploadPdf(file, category)
    showPdfUpload.value = false
    loadEntries()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || 'PDF上传失败'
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
  try {
    await store.reindexEntry(entry.id)
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '重建索引失败'
  }
}

async function handleReindexAll() {
  try {
    await store.reindexAll()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '全部重建索引失败'
  }
}
</script>

<template>
  <div class="knowledge-page">
    <div class="page-toolbar">
      <div class="filters">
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
      <div class="actions">
        <button class="btn btn-secondary" @click="handleReindexAll">
          <AppIcon name="search" :size="14" /> 全部索引
        </button>
        <button class="btn btn-secondary" @click="showWechatImport = true">
          <AppIcon name="smartphone" :size="15" /> 导入公众号
        </button>
        <button class="btn btn-secondary" @click="showPdfUpload = true">
          <AppIcon name="upload-cloud" :size="15" /> 上传 PDF
        </button>
        <button class="btn btn-primary" @click="handleNew">+ 新建条目</button>
      </div>
    </div>

    <div v-if="error" class="error-banner">
      <span>{{ error }}</span>
      <button class="btn btn-ghost" @click="error = ''">✕</button>
    </div>

    <EntryTable
      :entries="store.entries"
      :loading="store.loading"
      :error="store.error"
      @edit="handleEdit"
      @delete="handleDeleteClick"
      @reindex="handleReindexEntry"
      @retry="loadEntries"
    />

    <EntryForm :show="showForm" :entry="editingEntry" @close="showForm = false" @save="handleSave" />

    <PdfUploadDialog :show="showPdfUpload" @close="showPdfUpload = false" @upload="handlePdfUpload" />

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

@media (max-width: 767px) {
  .page-toolbar {
    flex-direction: column;
    align-items: stretch;
  }

  .filters {
    flex-wrap: wrap;
  }

  .actions {
    justify-content: flex-end;
  }
}
</style>
