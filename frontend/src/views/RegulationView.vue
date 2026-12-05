<script setup>
import { ref, onMounted } from 'vue'
import { extractErrorMessage } from '../api/client'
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
import ModalShell from '../components/common/ModalShell.vue'
import PagerBar from '../components/common/PagerBar.vue'
import { notify } from '../composables/useNotice'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { categoryLabel } from '../utils/displayLabels'
import { isImeEnter } from '../utils/keyboard'
import { safeExternalUrl } from '../utils/url'

const PAGE_SIZE = 20
const authStore = useAuthStore()

const regulations = ref([])
const total = ref(0)
const page = ref(1)
// 防过期交给 useAsyncGuard：搜索/翻页共用 latestKey 'regulations'， 只有最后一次请求能写列表；loading 只看 pending，error 由 guard 统一收口
const { loading, error, run } = useAsyncGuard('搜索失败')
const query = ref('')
const category = ref('')
const selectedReg = ref(null)

// 表单状态
const showForm = ref(false)
const editingReg = ref(null)
const formError = ref('')
const formSaving = ref(false)

// 重建索引与删除确认状态
const reindexing = ref(false)
const reindexingId = ref(null)
const showDeleteConfirm = ref(false)
const deletingReg = ref(null)
const deleting = ref(false)
const deleteError = ref('')

/** 输入法选字时的 Enter 只上屏，不触发搜索 */
function onSearchEnter(event) {
  if (isImeEnter(event)) return
  doSearch()
}

const formFields = [
  { key: 'title', label: '标题', type: 'text', placeholder: '请输入标题', required: true },
  {
    key: 'category',
    label: '分类',
    type: 'select',
    options: [
      { value: 'borrowing', label: '借阅规则' },
      { value: 'conduct', label: '行为规范' },
      { value: 'service', label: '服务指南' },
    ],
  },
  { key: 'effective_date', label: '生效日期', type: 'date' },
  { key: 'content', label: '内容', type: 'textarea', rows: 10, placeholder: '请输入规章内容' },
]

const categories = [
  '',
  ...formFields.find((field) => field.key === 'category').options.map((item) => item.value),
]
onMounted(() => {
  doSearch()
})

/** do检索信息 */
async function doSearch() {
  page.value = 1
  await fetchPage()
}

/**
 * 抓取页码信息
 */
async function fetchPage() {
  const data = await run(
    () =>
      searchRegulations({
        q: query.value,
        category: category.value,
        page: page.value,
        size: PAGE_SIZE,
      }),
    { latest: true, latestKey: 'regulations' },
  )
  // undefined = 过期丢弃或失败（错误已进 guard 的 error ref）：列表保持原样
  if (!data) return
  regulations.value = data.items
  total.value = data.total
}

/** change页码信息 */
function changePage(next) {
  page.value = next
  fetchPage()
}

/** 重置Filters信息 */
function resetFilters() {
  query.value = ''
  category.value = ''
  doSearch()
}

/** 显示ReindexNotice信息 */
function showReindexAllNotice(result) {
  const total = result?.total ?? 0
  const indexed = result?.indexed ?? 0
  const errorCount = Array.isArray(result?.errors) ? result.errors.length : Number(result?.errors || 0)
  if (errorCount > 0) {
    notify(`索引重建完成，成功 ${indexed}/${total} 条，失败 ${errorCount} 条`, 'error')
  } else {
    notify(`索引重建成功，共处理 ${indexed}/${total} 条`)
  }
}

// 管理员：表单处理

/** 打开NewForm信息 */
function openNewForm() {
  editingReg.value = null
  formError.value = ''
  showForm.value = true
}

/** 打开EditForm信息 */
function openEditForm(reg) {
  editingReg.value = reg
  formError.value = ''
  showForm.value = true
}

/** 打开EditDetail信息 */
function openEditFromDetail(reg) {
  selectedReg.value = null
  openEditForm(reg)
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
    const body = { ...data }
    if (!body.effective_date) body.effective_date = null
    if (editingReg.value) {
      await updateRegulation(editingReg.value.id, body)
    } else {
      await createRegulation(body)
    }
    showForm.value = false
    notify('规章已保存')
    doSearch()
  } catch (e) {
    formError.value = extractErrorMessage(e, '保存失败')
  } finally {
    formSaving.value = false
  }
}

/** 处理删除Click信息 */
function handleDeleteClick(reg) {
  deletingReg.value = reg
  deleteError.value = ''
  showDeleteConfirm.value = true
}

/**
 * 处理删除确认信息
 */
async function handleDeleteConfirm() {
  if (!deletingReg.value) return
  const deletedId = deletingReg.value.id
  deleting.value = true
  try {
    await deleteRegulation(deletedId)
    showDeleteConfirm.value = false
    if (selectedReg.value?.id === deletedId) selectedReg.value = null
    deletingReg.value = null
    notify('规章已删除')
    doSearch()
  } catch (e) {
    // 失败时报在确认框内部：页面横幅会被弹窗遮罩挡住，而横幅上的「重试」 重跑的是搜索，对删除失败文不对题
    deleteError.value = extractErrorMessage(e, '删除失败')
  } finally {
    deleting.value = false
  }
}

/**
 * 处理Reindex信息
 */
async function handleReindexAll() {
  reindexing.value = true
  error.value = ''
  try {
    const result = await reindexAllRegulations()
    showReindexAllNotice(result)
    await doSearch()
  } catch (e) {
    notify(`重建索引失败：${extractErrorMessage(e, '重建索引失败')}`, 'error')
  } finally {
    reindexing.value = false
  }
}

/**
 * 处理ReindexOne信息
 *
 * @param reg 参数值
 */
async function handleReindexOne(reg) {
  if (reindexingId.value) return
  error.value = null
  reindexingId.value = reg.id
  try {
    await reindexRegulation(reg.id)
    reg.is_vectorized = true
    notify(`「${reg.title}」索引重建成功`)
  } catch (e) {
    notify(`「${reg.title}」索引重建失败：${extractErrorMessage(e, '重建索引失败')}`, 'error')
  } finally {
    reindexingId.value = null
  }
}
</script>

<template>
  <div class="regulation-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">读者服务</p>
        <h1>规章制度</h1>
        <p class="page-subtitle">汇集借阅规则、行为规范与服务指南</p>
      </div>
    </header>

    <div class="list-toolbar">
      <label class="search-field">
        <AppIcon name="search" :size="15" />
        <input
          v-model="query"
          type="search"
          placeholder="输入规章标题或关键词"
          aria-label="输入规章标题或关键词"
          @keydown.enter="onSearchEnter"
        />
      </label>
      <select v-model="category" class="toolbar-select" aria-label="规章分类">
        <option v-for="c in categories" :key="c" :value="c">{{ c ? categoryLabel(c) : '全部分类' }}</option>
      </select>
      <button class="btn btn-sm" @click="doSearch">搜索</button>
      <button v-if="authStore.isAdmin" class="btn btn-secondary btn-sm" @click="openNewForm">
        + 新建规章
      </button>
      <button
        v-if="authStore.isAdmin"
        class="btn btn-secondary btn-sm"
        :disabled="reindexing"
        @click="handleReindexAll"
      >
        <span v-if="reindexing" class="btn-spinner"></span>
        {{ reindexing ? '索引中…' : '重建索引' }}
      </button>
    </div>

    <div v-if="loading" class="status-msg" role="status">搜索中…</div>
    <div v-else-if="error" class="status-msg error" role="alert">
      <span>{{ error }}</span>
      <span class="banner-actions">
        <button class="btn btn-secondary btn-sm" @click="doSearch">重试</button>
        <button class="btn btn-ghost btn-sm" @click="error = ''">关闭</button>
      </span>
    </div>
    <div v-else-if="regulations.length === 0" class="empty-state">
      <AppIcon name="clipboard-list" :size="40" />
      <p>未找到相关规章制度</p>
      <button v-if="query || category" class="btn btn-secondary btn-sm" @click="resetFilters">
        清除筛选
      </button>
    </div>

    <div v-else class="reg-list">
      <!-- 卡片外壳本身不可点：整卡 @click 会让键盘用户只能靠卡内小按钮进详情， -->
      <div v-for="reg in regulations" :key="reg.id" class="reg-card">
        <div class="reg-header">
          <h3>{{ reg.title }}</h3>
          <span class="badge badge-info">{{ categoryLabel(reg.category) }}</span>
          <template v-if="authStore.isAdmin">
            <span v-if="reg.is_vectorized" class="badge badge-success">已索引</span>
            <span v-else class="badge badge-warning">未索引</span>
          </template>
        </div>
        <p class="reg-preview">{{ reg.content?.slice(0, 200) }}{{ reg.content?.length > 200 ? '…' : '' }}</p>
        <div class="reg-footer">
          <span class="card-meta" v-if="reg.effective_date">生效: {{ reg.effective_date }}</span>
          <span class="card-meta" v-else></span>
          <div class="reg-footer-actions">
            <button
              type="button"
              class="act-btn reg-open"
              :aria-label="`查看全文：${reg.title}`"
              @click.stop="selectedReg = reg"
            >
              查看全文
            </button>
            <div v-if="authStore.isAdmin" class="card-actions">
              <button
                v-if="!reg.is_vectorized"
                class="act-btn"
                :disabled="!!reindexingId"
                @click.stop="handleReindexOne(reg)"
              >
                {{ reindexingId === reg.id ? '索引中…' : '索引' }}
              </button>
              <button class="act-btn" @click.stop="openEditForm(reg)">编辑</button>
              <button class="act-btn act-del" @click.stop="handleDeleteClick(reg)">删除</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <PagerBar :page="page" :page-size="PAGE_SIZE" :total="total" @change="changePage" />

    <!-- 详情弹窗 -->
    <ModalShell
      v-if="selectedReg"
      :show="true"
      :title="selectedReg.title"
      max-width="700px"
      @close="selectedReg = null"
    >
      <span class="badge badge-info reg-category">
        {{ categoryLabel(selectedReg.category) }}
      </span>
      <div class="reg-content">{{ selectedReg.content }}</div>
      <a
        v-if="safeExternalUrl(selectedReg.source_url)"
        class="reg-source-link"
        :href="safeExternalUrl(selectedReg.source_url)"
        target="_blank"
        rel="noopener noreferrer"
      >
        <AppIcon name="external-link" :size="13" />
        查看官网原文
      </a>
      <template #footer>
        <span v-if="selectedReg.effective_date" class="reg-effective">
          生效日期：{{ selectedReg.effective_date }}
        </span>
        <button v-if="authStore.isAdmin" class="btn btn-secondary" @click="openEditFromDetail(selectedReg)">
          编辑
        </button>
        <button class="btn btn-secondary" @click="selectedReg = null">关闭</button>
      </template>
    </ModalShell>

    <!-- 弹窗 -->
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
      :message="`确定要删除「${deletingReg?.title}」吗？此操作不可恢复`"
      :error="deleteError"
      :busy="deleting"
      tone="danger"
      confirm-label="删除"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
  </div>
</template>

<style scoped>
.regulation-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.reg-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

/** 卡片外壳 */
/** 不设 cursor: pointer：外壳不可点，可点的只有卡内「查看全文」等按钮 */
.reg-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  transition: border-color var(--transition-fast);
}
.reg-card:hover {
  border-color: var(--color-text-muted);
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
  font-weight: var(--weight-semibold);
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reg-preview {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: var(--leading-body);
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

.reg-footer-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.reg-open {
  color: var(--color-primary-text);
}

/** 悬停或键盘聚焦时显示操作；触屏没有 hover，必须常显 */
.card-actions {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity var(--duration-fast);
}
.reg-card:hover .card-actions,
.reg-card:focus-within .card-actions {
  opacity: 1;
}
@media (hover: none) {
  .card-actions {
    opacity: 1;
  }
}

.banner-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.act-btn {
  position: relative;
  padding: 2px 8px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

/** 视觉保持原尺寸，实际命中区扩到 40px：四个操作按钮 gap 2px 相邻， */
.act-btn::before {
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: var(--radius-sm);
}
.act-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}
.act-del:hover {
  background: var(--color-error-bg);
  /** 错误底色上的前景用 --color-error-text：亮色下 --color-error 只有 4.4:1， */
  color: var(--color-error-text);
}

.reg-content {
  font-size: var(--text-base);
  line-height: 1.8;
  white-space: pre-wrap;
  margin: var(--space-4) 0;
  color: var(--color-text);
}

.reg-source-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-bottom: var(--space-3);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  text-decoration: none;
}

.reg-source-link:hover {
  text-decoration: underline;
}

.reg-category {
  display: inline-block;
  margin-bottom: var(--space-3);
}
.reg-effective {
  margin-right: auto;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

@media (max-width: 767px) {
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
  animation: spin var(--duration-spin) linear infinite;
  vertical-align: middle;
  margin-right: var(--space-1);
}
</style>
