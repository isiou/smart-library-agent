<script setup>
import { onMounted, ref } from 'vue'
import { useKnowledgeStore } from '../stores/knowledge'
import EntryTable from '../components/knowledge/EntryTable.vue'
import EntryForm from '../components/knowledge/EntryForm.vue'
import PdfUploadDialog from '../components/knowledge/PdfUploadDialog.vue'
import WechatImportDialog from '../components/knowledge/WechatImportDialog.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'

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
    console.error('Save failed:', e)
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
    console.error('Delete failed:', e)
  }
}

async function handlePdfUpload(file, category) {
  try {
    await store.uploadPdf(file, category)
    showPdfUpload.value = false
    loadEntries()
  } catch (e) {
    console.error('Upload failed:', e)
  }
}

async function handleWechatImport(data) {
  try {
    await store.importWechat(data)
    showWechatImport.value = false
    loadEntries()
  } catch (e) {
    console.error('Import failed:', e)
  }
}
</script>

<template>
  <div class="knowledge-page">
    <div class="page-toolbar">
      <div class="filters">
        <select v-model="categoryFilter" @change="loadEntries">
          <option value="">全部分类</option>
          <option value="general">通用</option>
          <option value="faq">常见问答</option>
          <option value="announcement">公告</option>
          <option value="regulation">规章制度</option>
        </select>
        <select v-model="sourceFilter" @change="loadEntries">
          <option value="">全部来源</option>
          <option value="manual">手动</option>
          <option value="pdf">PDF</option>
          <option value="wechat">公众号</option>
        </select>
      </div>
      <div class="actions">
        <button class="btn-secondary" @click="showWechatImport = true">📱 导入公众号</button>
        <button class="btn-secondary" @click="showPdfUpload = true">📄 上传 PDF</button>
        <button class="btn-primary" @click="handleNew">+ 新建条目</button>
      </div>
    </div>

    <EntryTable
      :entries="store.entries"
      :loading="store.loading"
      @edit="handleEdit"
      @delete="handleDeleteClick"
    />

    <div class="pagination" v-if="store.total > 20">
      <span>共 {{ store.total }} 条</span>
    </div>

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
  gap: 16px;
}
.page-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.filters {
  display: flex;
  gap: 8px;
}
.filters select {
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 13px;
  background: var(--bg-card);
  color: var(--text);
}
.actions {
  display: flex;
  gap: 8px;
}
.btn-primary {
  padding: 8px 16px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 13px;
  font-weight: 500;
}
.btn-secondary {
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg-card);
  color: var(--text);
  font-size: 13px;
}
.btn-secondary:hover {
  background: var(--bg);
}
.pagination {
  text-align: center;
  color: var(--text-secondary);
  font-size: 13px;
}
</style>
