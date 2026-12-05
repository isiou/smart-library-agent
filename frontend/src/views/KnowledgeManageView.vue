<script setup>
/** 知识库管理页 */
import { computed, h, onMounted, onUnmounted, ref, watch } from 'vue'
import { NDataTable } from 'naive-ui'
import * as knowledgeApi from '../api/knowledge'
import { extractErrorMessage } from '../api/client'
import { useKnowledgeStore } from '../stores/knowledge'
import { useAuthStore } from '../stores/auth'
import AdminFormModal from '../components/common/AdminFormModal.vue'
import PdfUploadDialog from '../components/knowledge/PdfUploadDialog.vue'
import WechatImportDialog from '../components/knowledge/WechatImportDialog.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import BaseModal from '../components/common/BaseModal.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { KNOWLEDGE_CATEGORIES, KNOWLEDGE_CATEGORY_OPTIONS, KNOWLEDGE_SOURCES } from '../utils/knowledgeMeta'
import { formatDate, formatNumber } from '../utils/format'
import { isImeEnter } from '../utils/keyboard'
import { safeExternalUrl } from '../utils/url'
import { notify } from '../composables/useNotice'

const store = useKnowledgeStore()
const authStore = useAuthStore()
const isAdmin = computed(() => authStore.isAdmin)

const query = ref('')
const categoryFilter = ref('')
const sourceFilter = ref('')
const page = ref(1)

// 空结果有两种含义：库里确实没有内容，或者当前筛选条件没有命中
const hasFilter = computed(() => !!(query.value.trim() || categoryFilter.value || sourceFilter.value))

/** 清空Filters信息 */
function clearFilters() {
  query.value = ''
  categoryFilter.value = ''
  sourceFilter.value = ''
  onFilterChange()
}

const PS_KEY = 'knowledge_page_size'
const PAGE_SIZES = [10, 25, 50, 100]
const storedPageSize = parseInt(localStorage.getItem(PS_KEY), 10)
const pageSize = ref(PAGE_SIZES.includes(storedPageSize) ? storedPageSize : 25)
watch(pageSize, (v) => localStorage.setItem(PS_KEY, String(v)))

const stats = ref(null)
const statsError = ref(false)

// 窄屏隐藏次要列，而不是让操作列被横向滚动藏到最右边
const isNarrow = ref(false)
const isMobile = ref(false)
/** 同步Viewport信息 */
function syncViewport() {
  if (typeof window === 'undefined') return
  const contentWidth = window.innerWidth >= 1024 ? window.innerWidth - 240 - 48 : window.innerWidth - 48
  isNarrow.value = contentWidth < 900
  isMobile.value = contentWidth < 480
}
syncViewport()
onMounted(() => {
  syncViewport()
  window.addEventListener('resize', syncViewport)
})
onUnmounted(() => window.removeEventListener('resize', syncViewport))

const showForm = ref(false)
const showPdfUpload = ref(false)
const uploadingPdf = ref(false)
const pdfError = ref('')
const showWechatImport = ref(false)
const wechatImporting = ref(false)
const wechatImportError = ref('')
const reindexing = ref(false)
const reindexingId = ref(null)
const showDeleteConfirm = ref(false)
const selectedEntry = ref(null)
const editingEntry = ref(null)
const deletingEntry = ref(null)
const deleting = ref(false)
const deleteError = ref('')
const formSaving = ref(false)
const formError = ref('')

const selectedRowKeys = ref([])
const batchReindexing = ref(false)
const showBatchDeleteConfirm = ref(false)
const batchDeleting = ref(false)
const batchDeleteDone = ref(0)

const selectMode = computed(() => selectedRowKeys.value.length > 0)
const listError = computed(() => store.error || '')

/** 远程分页对象：翻页 / 每页条数 / 跳页都由 Naive 分页条接管 */
const pagination = computed(() => ({
  page: page.value,
  pageSize: pageSize.value,
  itemCount: store.total,
  pageSizes: PAGE_SIZES,
  showSizePicker: true,
  showQuickJumper: true,
  onChange: onPaginationChange,
  onUpdatePageSize: onPageSizeChange,
  prefix: ({ itemCount }) => `共 ${formatNumber(itemCount)} 条`,
}))

/** 表格列
 * @param label 参数值
 * @param onClick 参数值
 */
function linkBtn(label, onClick, { danger = false } = {}) {
  return h(
    'button',
    {
      type: 'button',
      style: `background: none; border: none; padding: 0; cursor: pointer; font-size: var(--text-sm); color: ${
        danger ? 'var(--color-error)' : 'var(--color-primary-text)'
      }`,
      onClick,
    },
    label,
  )
}

const columns = computed(() => [
  { type: 'selection' },
  {
    title: '题名',
    key: 'title',
    minWidth: isMobile.value ? 130 : 220,
    ellipsis: { tooltip: true },
  },
  ...(isNarrow.value
    ? []
    : [
        { title: '分类', key: 'category', width: 120, render: (row) => row.category || '—' },
        { title: '来源', key: 'source', width: 140, render: (row) => row.source || '—' },
      ]),
  ...(isMobile.value
    ? []
    : [
        {
          title: '索引',
          key: 'index_status',
          width: 100,
          render: (row) => {
            const [label, cls] = row.is_vectorized
              ? ['已索引', 'badge-success']
              : entryFailed(row)
                ? ['处理失败', 'badge-error']
                : entryProcessing(row)
                  ? ['处理中', 'badge-info']
                  : ['未索引', 'badge-warning']
            return h('span', { class: ['badge', cls] }, label)
          },
        },
      ]),
  ...(isNarrow.value
    ? []
    : [
        {
          title: '创建时间',
          key: 'created_at',
          width: 130,
          render: (row) => formatDate(row.created_at, { style: 'locale' }),
        },
      ]),
  {
    title: '操作',
    key: 'actions',
    width: isMobile.value ? 170 : 190,
    // 极窄屏仍可能需要横向滚动：操作列固定在右侧，避免用户滑到最右才够得着
    fixed: 'right',
    render: (row) =>
      h('div', { style: 'display: flex; gap: 10px; white-space: nowrap' }, [
        linkBtn('查看', () => (selectedEntry.value = row)),
        row.is_vectorized || !row.content
          ? null
          : linkBtn(reindexingId.value === row.id ? '索引中…' : '索引', () => handleReindexEntry(row)),
        linkBtn('编辑', () => handleEdit(row)),
        linkBtn('删除', () => handleDeleteClick(row), { danger: true }),
      ]),
  },
])

const tableScrollX = computed(() => {
  if (!isNarrow.value) return 900
  return isMobile.value ? 340 : undefined
})

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题', required: true },
  {
    key: 'category',
    label: '分类',
    type: 'select',
    options: KNOWLEDGE_CATEGORY_OPTIONS,
  },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入内容' },
]

/** 抓取Params信息 */
function fetchParams() {
  return {
    page: page.value,
    size: pageSize.value,
    q: query.value.trim(),
    category: categoryFilter.value,
    source: sourceFilter.value,
  }
}

/** 加载Stats信息 */
async function loadStats() {
  try {
    stats.value = await knowledgeApi.getStats()
    statsError.value = false
  } catch {
    // 概览是辅助信息；列表本身仍可用时不必因它弹错，但要说明缺了哪一块
    statsError.value = true
  }
}

/** 加载Entries信息 */
async function loadEntries() {
  loadStats()
  await store.fetchEntries(fetchParams())
  // 删除末页最后一条后，当前页码可能已经越界；夹到最后一页并重取
  const pages = Math.max(1, Math.ceil(store.total / pageSize.value))
  if (page.value > pages) {
    page.value = pages
    await store.fetchEntries(fetchParams())
  }
}

/** 过滤Change信息 */
function onFilterChange() {
  page.value = 1
  clearSelection()
  loadEntries()
}

/** 检索Enter信息 */
function onSearchEnter(event) {
  // 中文输入法选字时的 Enter 只上屏，不触发搜索
  if (isImeEnter(event)) return
  onFilterChange()
}

/** Naive 分页条回调：换页 / 改每页条数都回第一页语义由调用方定，这里保持选中清空 */
function onPaginationChange(nextPage) {
  page.value = nextPage
  clearSelection()
  loadEntries()
}

/** 页码SizeChange信息 */
function onPageSizeChange(size) {
  pageSize.value = size
  page.value = 1
  clearSelection()
  loadEntries()
}

/** CheckedRowKeys信息 */
function onCheckedRowKeys(keys) {
  selectedRowKeys.value = keys
}

/** 清空Selection信息 */
function clearSelection() {
  selectedRowKeys.value = []
}

/** 成功/失败反馈统一走 useNotice 的全局轻提示；批量结果按实际计数措辞
 * @param result 参数值
 */
function showReindexAllNotice(result) {
  const total = result?.total ?? 0
  const indexed = result?.indexed ?? 0
  const skipped = Array.isArray(result?.skipped_empty)
    ? result.skipped_empty.length
    : Number(result?.skipped_empty || 0)
  const errorCount = Array.isArray(result?.errors) ? result.errors.length : Number(result?.errors || 0)
  if (errorCount > 0) {
    notify(`索引重建完成，成功 ${indexed}/${total} 条，失败 ${errorCount} 条`, 'error')
  } else if (skipped > 0) {
    notify(`索引重建完成，成功 ${indexed}/${total} 条，跳过空正文 ${skipped} 条`, 'success')
  } else {
    notify(`索引重建成功，共处理 ${indexed}/${total} 条`, 'success')
  }
}

/** 处理New信息 */
function handleNew() {
  editingEntry.value = null
  formError.value = ''
  showForm.value = true
}

/** 处理Edit信息 */
function handleEdit(entry) {
  editingEntry.value = entry
  formError.value = ''
  showForm.value = true
}

/** edit清空Selection信息 */
function editAndClearSelection(entry) {
  selectedEntry.value = null
  handleEdit(entry)
}

/**
 * 处理保存信息
 *
 * @param data 参数值
 */
async function handleSave(data) {
  formSaving.value = true
  formError.value = ''
  try {
    const saved = editingEntry.value
      ? await store.updateEntry(editingEntry.value.id, data)
      : await store.createEntry({ ...data, source: '手动录入' })
    showForm.value = false
    loadEntries()
    // 后端在「正文已保存但嵌入失败」时返回 2xx + index_warning（API_STYLE 约定）， 不消费这条通道的话，用户会以为内容已经能被检索到
    if (saved?.index_warning) notify(saved.index_warning, 'warning', { duration: 0 })
  } catch (e) {
    formError.value = extractErrorMessage(e, '保存失败')
  } finally {
    formSaving.value = false
  }
}

/** 处理删除Click信息 */
function handleDeleteClick(entry) {
  deletingEntry.value = entry
  deleteError.value = ''
  deleting.value = false
  showDeleteConfirm.value = true
}

/**
 * 处理删除确认信息
 */
async function handleDeleteConfirm() {
  if (!deletingEntry.value || deleting.value) return
  deleting.value = true
  deleteError.value = ''
  try {
    const deletedId = deletingEntry.value.id
    await store.deleteEntry(deletedId)
    showDeleteConfirm.value = false
    if (selectedEntry.value?.id === deletedId) selectedEntry.value = null
    deletingEntry.value = null
    clearSelection()
    loadEntries()
  } catch (e) {
    // 弹窗保持打开，错误放在弹窗内：页面横幅会被遮罩挡住，用户看不到失败
    deleteError.value = extractErrorMessage(e, '删除失败')
  } finally {
    deleting.value = false
  }
}

/**
 * 处理Batch删除信息
 */
async function handleBatchDelete() {
  if (batchDeleting.value) return
  batchDeleting.value = true
  const ids = [...selectedRowKeys.value]
  let ok = 0
  let fail = 0
  // 有限并发地分批删：一次全发会同时打出一两百个 DELETE，既慢又容易整批超时
  const CHUNK = 8
  for (let i = 0; i < ids.length; i += CHUNK) {
    const results = await Promise.allSettled(ids.slice(i, i + CHUNK).map((id) => store.deleteEntry(id)))
    for (const r of results) {
      if (r.status === 'fulfilled') ok += 1
      else fail += 1
    }
    batchDeleteDone.value = ok + fail
  }
  showBatchDeleteConfirm.value = false
  clearSelection()
  loadEntries()
  if (fail > 0) notify(`删除完成：成功 ${ok} 条，失败 ${fail} 条`, 'error')
  else notify(`已删除 ${ok} 条`, 'success')
  batchDeleting.value = false
  batchDeleteDone.value = 0
}

/**
 * 处理BatchReindex信息
 */
async function handleBatchReindex() {
  if (batchReindexing.value) return
  batchReindexing.value = true
  const ids = [...selectedRowKeys.value]
  let ok = 0
  let fail = 0
  // 与批量删除同理：分批重建，避免并发打满后端
  const CHUNK = 4
  for (let i = 0; i < ids.length; i += CHUNK) {
    const results = await Promise.allSettled(ids.slice(i, i + CHUNK).map((id) => store.reindexEntry(id)))
    for (const r of results) {
      if (r.status === 'fulfilled') ok += 1
      else fail += 1
    }
  }
  clearSelection()
  loadEntries()
  if (fail > 0) notify(`索引完成：成功 ${ok} 条，失败 ${fail} 条`, 'error')
  else notify(`已重建 ${ok} 条索引`, 'success')
  batchReindexing.value = false
}

// 每个 `entry_id` 一份独立 timer：连传多个 PDF 时各跟各的状态，互不干扰
const pdfPollTimers = new Map()

/** 停掉单个条目的状态轮询；只清自己的 timer，不动其他条目的 */
function stopPdfPoll(entryId) {
  const timer = pdfPollTimers.get(entryId)
  if (timer !== undefined) {
    clearInterval(timer)
    pdfPollTimers.delete(entryId)
  }
}

onMounted(loadEntries)

onUnmounted(() => {
  for (const timer of pdfPollTimers.values()) {
    clearInterval(timer)
  }
  pdfPollTimers.clear()
})

/** 打开Pdf上传信息 */
function openPdfUpload() {
  pdfError.value = ''
  showPdfUpload.value = true
}

/**
 * 处理Pdf上传信息
 *
 * @param file 参数值
 * @param category 参数值
 * @param refine 参数值
 * @param refineProvider 参数值
 */
async function handlePdfUpload(file, category, refine, refineProvider) {
  uploadingPdf.value = true
  pdfError.value = ''
  try {
    const upload = await knowledgeApi.uploadPdf(file, category, refine, refineProvider)
    showPdfUpload.value = false
    loadEntries()
    // 上传请求返回只代表「已受理、后台开始整理」（分钟级）
    notify('PDF 已提交，正在后台整理，完成后条目会出现在列表中')
    // 按 `entry_id` 轮询后端的处理状态，而不是拉整张列表、靠「有没有正文为空的 PDF」去猜：猜错时要么一直转圈，要么提前停下，而用户看到的是同一条条目
    const entryId = upload?.entry_id
    if (entryId && !pdfPollTimers.has(entryId)) {
      let pollCount = 0
      const timer = setInterval(async () => {
        pollCount++
        try {
          const state = await knowledgeApi.getPdfStatus(entryId)
          if (state.status !== 'processing' || pollCount > 40) {
            stopPdfPoll(entryId)
            if (pollCount > 40) {
              notify('PDF 整理时间较长，已停止跟进，可稍后刷新列表确认结果')
            }
            await loadEntries()
          }
        } catch {
          if (pollCount > 40) {
            stopPdfPoll(entryId)
            notify('PDF 整理时间较长，已停止跟进，可稍后刷新列表确认结果')
          }
        }
      }, 3000)
      pdfPollTimers.set(entryId, timer)
    }
  } catch (e) {
    // 上传超时可能已经在服务端落盘并建好条目，笼统的「请稍后重试」会诱导重复导入； 其它错误仍按后端 detail 展示（体积超限有明确文案）
    pdfError.value = extractErrorMessage(
      e,
      'PDF上传失败',
      '上传超时，请回到列表确认是否已导入，再决定是否重试',
    )
  } finally {
    uploadingPdf.value = false
  }
}

/** 打开WechatImport信息 */
function openWechatImport() {
  wechatImportError.value = ''
  showWechatImport.value = true
}

/**
 * 处理WechatImport信息
 *
 * @param data 参数值
 */
async function handleWechatImport(data) {
  wechatImporting.value = true
  wechatImportError.value = ''
  try {
    const entry = await store.importWechat(data)
    showWechatImport.value = false
    loadEntries()
    if (entry?.index_warning) notify(entry.index_warning, 'warning', { duration: 0 })
  } catch (e) {
    wechatImportError.value = extractErrorMessage(e, '微信导入失败')
  } finally {
    wechatImporting.value = false
  }
}

/**
 * 处理ReindexEntry信息
 *
 * @param entry 参数值
 */
async function handleReindexEntry(entry) {
  if (reindexingId.value) return
  reindexingId.value = entry.id
  try {
    await store.reindexEntry(entry.id)
    loadStats()
    notify(`「${entry.title}」索引重建成功`, 'success')
  } catch (e) {
    notify(`「${entry.title}」索引重建失败：${extractErrorMessage(e, '重建索引失败')}`, 'error')
  } finally {
    reindexingId.value = null
  }
}

/**
 * 处理Reindex信息
 */
async function handleReindexAll() {
  reindexing.value = true
  try {
    const result = await knowledgeApi.reindexAll()
    showReindexAllNotice(result)
    await loadEntries()
  } catch (e) {
    notify(`全部重建索引失败：${extractErrorMessage(e, '全部重建索引失败')}`, 'error')
  } finally {
    reindexing.value = false
  }
}

/** 只有后端明确标记 processing 才算处理中；手工新建的空正文条目不是抽取任务 */
function entryProcessing(entry) {
  if (entry.status === 'processing') return true
  // 旧数据没有 status 时退回「正文为空」判据，保持兼容
  if (entry.status) return false
  return !entry.content
}

/** PDF 抽取失败：只有 `status` 能区分「失败」与「还在处理」，失败必须可见、可重传 */
function entryFailed(entry) {
  return entry.status === 'failed'
}
</script>

<template>
  <div class="km-page">
    <header class="page-head">
      <div class="head-copy">
        <p class="eyebrow">参考资料 · 内容与索引</p>
        <h1>知识库</h1>
        <p class="page-subtitle">管理知识条目、分类与语义索引</p>
      </div>
      <div v-if="isAdmin" class="head-actions">
        <button class="btn btn-secondary" type="button" :disabled="reindexing" @click="handleReindexAll">
          <AppIcon :name="reindexing ? 'loader' : 'refresh-cw'" :size="14" />
          {{ reindexing ? '重建中…' : '重建索引' }}
        </button>
        <button class="btn btn-secondary" type="button" @click="openWechatImport">
          <AppIcon name="link" :size="14" /> 导入公众号
        </button>
        <button class="btn btn-secondary" type="button" @click="openPdfUpload">
          <AppIcon name="upload" :size="14" /> 上传 PDF
        </button>
        <button class="btn" type="button" @click="handleNew">
          <AppIcon name="plus" :size="14" /> 新建条目
        </button>
      </div>
    </header>

    <section v-if="stats" class="stat-strip" aria-label="知识库概览">
      <div class="item">
        <span class="value">{{ formatNumber(stats.total) }}</span>
        <span class="label">知识条目</span>
      </div>
      <div class="item">
        <span class="value">{{ formatNumber(stats.indexed) }}</span>
        <span class="label">已索引</span>
      </div>
      <div class="item">
        <span class="value">{{ formatNumber(stats.unindexed) }}</span>
        <span class="label">待索引</span>
      </div>
      <div class="item">
        <span class="value">{{ formatNumber(stats.categories) }}</span>
        <span class="label">分类</span>
      </div>
    </section>
    <p v-if="statsError" class="muted small">概览统计暂不可用，列表仍可正常使用</p>

    <div class="list-toolbar">
      <label class="search-field">
        <AppIcon name="search" :size="15" />
        <input
          v-model="query"
          type="search"
          aria-label="搜索标题或内容"
          placeholder="搜索标题或内容"
          @keydown.enter="onSearchEnter"
        />
      </label>
      <select v-model="categoryFilter" class="toolbar-select" aria-label="分类筛选" @change="onFilterChange">
        <option value="">全部分类</option>
        <option v-for="c in KNOWLEDGE_CATEGORIES" :key="c" :value="c">{{ c }}</option>
      </select>
      <select v-model="sourceFilter" class="toolbar-select" aria-label="来源筛选" @change="onFilterChange">
        <option value="">全部来源</option>
        <option v-for="s in KNOWLEDGE_SOURCES" :key="s" :value="s">{{ s }}</option>
      </select>
      <button class="btn btn-sm" type="button" @click="onFilterChange">搜索</button>
    </div>

    <transition name="slide-down">
      <div v-if="isAdmin && selectMode" class="batch-bar">
        <div class="batch-left">
          <span class="batch-count"
            >已选 <b>{{ selectedRowKeys.length }}</b> 项</span
          >
        </div>
        <div class="batch-actions">
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            :disabled="batchReindexing"
            @click="handleBatchReindex"
          >
            <AppIcon name="refresh-cw" :size="13" /> 批量索引
          </button>
          <button class="btn btn-ghost-danger btn-sm" type="button" @click="showBatchDeleteConfirm = true">
            <AppIcon name="trash-2" :size="13" /> 批量删除
          </button>
          <button class="btn btn-ghost btn-sm" type="button" @click="clearSelection">取消</button>
        </div>
      </div>
    </transition>

    <div v-if="listError" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ listError }}</span>
      </span>
      <button class="btn btn-ghost btn-sm" type="button" @click="loadEntries()">重试</button>
    </div>

    <div v-if="store.loading && !store.entries.length" class="state-card" role="status">
      <AppIcon name="loader" :size="18" />
      <span>正在加载知识条目…</span>
    </div>
    <div v-else-if="!store.entries.length" class="state-card">
      <span class="empty-icon">
        <AppIcon name="file-text" :size="22" />
      </span>
      <strong>{{
        listError ? '知识条目加载失败' : hasFilter ? '没有符合条件的内容' : '暂无知识库条目'
      }}</strong>
      <span>{{
        listError
          ? '请检查网络后重试'
          : hasFilter
            ? '当前搜索或筛选条件没有命中，可清除条件后重试'
            : '点击「新建条目」或「上传 PDF」添加内容'
      }}</span>
      <button
        v-if="!listError && hasFilter"
        class="btn btn-secondary btn-sm"
        type="button"
        @click="clearFilters"
      >
        清除筛选
      </button>
    </div>

    <!-- 列表用 NDataTable：勾选列接批量操作（表头复选框 = 全选本页）， -->
    <div v-else class="table-shell">
      <n-data-table
        remote
        :columns="columns"
        :data="store.entries"
        :loading="store.loading"
        :pagination="pagination"
        :row-key="(row) => row.id"
        :checked-row-keys="selectedRowKeys"
        size="small"
        :bordered="false"
        :scroll-x="tableScrollX"
        @update:checked-row-keys="onCheckedRowKeys"
      />
    </div>

    <BaseModal
      v-if="selectedEntry"
      :title="selectedEntry.title"
      max-width="760px"
      @close="selectedEntry = null"
    >
      <div class="entry-detail">
        <div class="entry-tags">
          <span class="tag cat">{{ selectedEntry.category }}</span>
          <span class="tag src">{{ selectedEntry.source }}</span>
          <span v-if="selectedEntry.is_vectorized" class="tag ok">已索引</span>
          <span v-else-if="entryFailed(selectedEntry)" class="tag err">处理失败</span>
          <span v-else-if="entryProcessing(selectedEntry)" class="tag busy">处理中</span>
          <span v-else class="tag warn">未索引</span>
          <a
            v-if="safeExternalUrl(selectedEntry.source_url)"
            class="detail-link"
            :href="safeExternalUrl(selectedEntry.source_url)"
            target="_blank"
            rel="noopener noreferrer"
          >
            原文
            <AppIcon name="external-link" :size="12" />
          </a>
        </div>
        <pre v-if="selectedEntry.content" class="entry-text">{{ selectedEntry.content }}</pre>
        <p v-else-if="entryFailed(selectedEntry)" class="muted">正文抽取失败，请删除后重新上传</p>
        <p v-else class="muted">正文处理中…</p>
        <footer class="entry-detail-foot">
          <span>{{ formatDate(selectedEntry.created_at, { style: 'locale' }) }}</span>
          <button
            v-if="isAdmin"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="editAndClearSelection(selectedEntry)"
          >
            编辑
          </button>
        </footer>
      </div>
    </BaseModal>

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
      :error="pdfError"
      @close="showPdfUpload = false"
      @upload="handlePdfUpload"
    />
    <WechatImportDialog
      :show="showWechatImport"
      :importing="wechatImporting"
      :error="wechatImportError"
      @close="showWechatImport = false"
      @import="handleWechatImport"
    />
    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除确认"
      :message="`确定要删除「${deletingEntry?.title}」吗？此操作不可恢复`"
      :error="deleteError"
      :busy="deleting"
      tone="danger"
      confirm-label="删除"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
    <ConfirmDialog
      :show="showBatchDeleteConfirm"
      title="批量删除确认"
      :message="
        batchDeleting
          ? `正在删除 ${batchDeleteDone}/${selectedRowKeys.length} 条…`
          : `确定要删除选中的 ${selectedRowKeys.length} 个条目吗？此操作不可恢复`
      "
      :busy="batchDeleting"
      tone="danger"
      confirm-label="删除选中"
      @confirm="handleBatchDelete"
      @cancel="showBatchDeleteConfirm = false"
    />
  </div>
</template>

<style scoped>
.km-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/** 页头 */
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-copy {
  min-width: 0;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

/** 批量操作 */
.batch-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-lg);
  background: var(--color-primary-light);
}

.batch-left,
.batch-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.batch-count {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.batch-count b {
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}

.slide-down-enter-active,
.slide-down-leave-active {
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.slide-down-enter-from,
.slide-down-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

/** 列表 */
.entry-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  white-space: nowrap;
}

.tag.cat {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.tag.ok {
  background: var(--color-success-bg);
  color: var(--color-success-text);
}

.tag.warn {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.tag.err {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.tag.busy {
  background: var(--color-info-bg);
  color: var(--color-info-text);
}

/** 状态 */
.state-card {
  display: grid;
  place-items: center;
  gap: var(--space-2);
  min-height: 220px;
}

.state-card strong {
  color: var(--color-text);
  font-size: var(--text-base);
}

.empty-icon {
  display: inline-grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

/** 详情 */
.entry-detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.entry-text {
  max-height: 55vh;
  margin: 0;
  padding: var(--space-3);
  overflow-y: auto;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text);
  font-family: inherit;
  font-size: var(--text-sm);
  line-height: 1.8;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.detail-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  text-decoration: none;
}

.detail-link:hover {
  text-decoration: underline;
}

.entry-detail-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

@media (max-width: 767px) {
  .page-head {
    align-items: flex-start;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1 1 calc(50% - var(--space-1));
  }

  .entry-tags {
    justify-content: flex-start;
  }

  .batch-bar {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
