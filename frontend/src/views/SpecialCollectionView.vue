<script setup>
/**
 * 特藏数字人文（Tier 2.5）
 *
 * 赛题方向「（三）2 数字人文与特藏活化」。三个能力：
 *   1) 特藏整理与检索（结构化 + 语义）
 *   2) 知识图谱可视化（力导向图，可点边查看原文摘录）
 *   3) 虚拟策展（生成展线，可沿动线浏览）
 *
 * 图谱由 GraphCanvas / AntV G6 渲染；本页面负责资源检索、管理与功能间联动。
 */
import {
  computed,
  defineAsyncComponent,
  defineComponent,
  h,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from 'vue'
import * as api from '../api/specialCollection'
import { extractErrorMessage } from '../api/client'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { scrollBehavior } from '../utils/motion'
import AppIcon from '../components/common/AppIcon.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import ModalShell from '../components/common/ModalShell.vue'
// G6 与布局引擎体积较大。首屏只需要资源卡片；图谱/详情抽屉改成按需加载，
// 否则打开特藏首页就要先下载整个图渲染引擎。
const AsyncLoading = defineComponent({
  name: 'SpecialAsyncLoading',
  render: () => h('p', { class: 'muted', style: 'padding: var(--space-4)' }, '加载中…'),
})
const AsyncError = defineComponent({
  name: 'SpecialAsyncError',
  render: () =>
    h('p', { class: 'muted', style: 'padding: var(--space-4)' }, '组件加载失败，请刷新页面重试。'),
})
function lazySpecial(loader) {
  return defineAsyncComponent({
    loader,
    loadingComponent: AsyncLoading,
    errorComponent: AsyncError,
    delay: 150,
    timeout: 20000,
  })
}
const GraphCanvas = lazySpecial(() => import('../components/special/GraphCanvas.vue'))
const ItemDetailDrawer = lazySpecial(() => import('../components/special/ItemDetailDrawer.vue'))
const ExhibitionEditor = lazySpecial(() => import('../components/special/ExhibitionEditor.vue'))
import { formatDate } from '../utils/format'
import { TYPE_COLORS as GRAPH_TYPE_COLORS, colorOf as graphColorOf } from '../utils/graphModel'

const auth = useAuthStore()
// SSR 守卫脚本会在没有 router 的独立上下文里直接挂载本组件；
// 这里允许 route/router 为空，深链只是增强体验，不能成为渲染的前提。
const route = useRoute() || null
const router = useRouter() || null

const TAB_NAMES = ['items', 'manage', 'graph', 'curation']
const NODE_KINDS = new Set(['person', 'org', 'place', 'work', 'event', 'time', 'keyword', 'concept'])

// 删除 / 重建前的确认统一走 `ConfirmDialog`：`window.confirm` 不可样式化，
// 与其余页面的确认框体验也不一致。
const pendingConfirm = ref(null)

function askConfirm(title, message, action) {
  pendingConfirm.value = { title, message, action }
}

function handlePendingConfirm() {
  const pending = pendingConfirm.value
  pendingConfirm.value = null
  pending?.action()
}

/** 只去掉已知的节点类型前缀；论文题名/期刊名里的冒号必须保留。 */
function nodeName(value) {
  const text = String(value || '')
  const separator = text.indexOf(':')
  if (separator < 0) return text
  return NODE_KINDS.has(text.slice(0, separator)) ? text.slice(separator + 1) : text
}

/** 展厅可以深链：/special?tab=graph、?tab=curation，刷新与分享都回到同一展区。 */
function tabFromQuery() {
  const value = String(route?.query?.tab || '')
  if (value === 'manage' && !auth.isAdmin) return 'items'
  return TAB_NAMES.includes(value) ? value : 'items'
}

const tab = ref(tabFromQuery())

const types = ref([])
const items = ref([])
const total = ref(0)
const page = ref(1)
const size = ref(12)
const keyword = ref('')
const itemsTypeFilter = ref('')
// 管理端归档筛选；公开展柜始终只请求 active，不受这里影响。
const itemsStatusFilter = ref('active')
const graphTypeFilter = ref('')

const semanticQuery = ref('')
const semanticHits = ref([])
const semanticEmpty = ref(false)
const itemsSection = ref(null)

const graph = ref({ nodes: [], edges: [], triple_count: 0 })
const graphStats = ref(null)
const graphLoading = ref(false)
const exhibitionsLoading = ref(false)

// 建立索引可能跑很久（全量约 25 分钟），要给出进行中的反馈
const reindexing = ref(false)
const notice = ref('')
const editingItemId = ref(null)
const savingItem = ref(false)
const extractingItemId = ref(null)
const resourceForm = ref(emptyResourceForm())
const resourceDialogOpen = ref(false)
const resourceError = ref('')
const selectedIds = ref([])
const batchBusy = ref(false)

const selectedItems = computed(() => items.value.filter((item) => selectedIds.value.includes(item.id)))
const selectedActiveCount = computed(
  () => selectedItems.value.filter((item) => item.status !== 'archived').length,
)
const selectedArchivedCount = computed(
  () => selectedItems.value.filter((item) => item.status === 'archived').length,
)
const pageAllSelected = computed(
  () => items.value.length > 0 && items.value.every((item) => selectedIds.value.includes(item.id)),
)
const someSelected = computed(() => selectedIds.value.length > 0 && !pageAllSelected.value)

function emptyResourceForm() {
  return {
    title: '',
    collection_type: 'minnan',
    creator: '',
    era: '',
    language: 'zh',
    carrier: '',
    description: '',
    content: '',
    source_url: '',
    keywords: '',
  }
}

/** 未索引的条目数 —— 决定要不要提醒管理员去建立索引。 */
const unindexedCount = computed(() => {
  // null 表示索引状态尚未读取；不能当成 0，否则按钮会在状态未知时触发强制全量重建。
  if (!graphStats.value) return null
  return Math.max((graphStats.value.items || 0) - (graphStats.value.indexed || 0), 0)
})
// 详情抽展（修复「无法显示详细档案」：卡片原本不可点击，没有任何详情入口）
const detailItemId = ref(null)
// 抽展可以在当前页内前后翻阅：列表顺序就是读者的浏览顺序。
const detailIndex = computed(() =>
  items.value.findIndex((item) => Number(item.id) === Number(detailItemId.value)),
)
const detailPrev = computed(() => (detailIndex.value > 0 ? items.value[detailIndex.value - 1] : null))
const detailNext = computed(() =>
  detailIndex.value >= 0 && detailIndex.value < items.value.length - 1
    ? items.value[detailIndex.value + 1]
    : null,
)
// 从详情里点「在图谱中聚焦」时把节点 id 传给图谱组件
const focusNodeId = ref('')

// 图谱有约 40 万条边，单次响应上限 1000。筛选是让图可读的主要手段。
const predicateFilter = ref('')
const subjectFilter = ref('')
const keywordFilter = ref('')
const edgeLimit = ref(300)
const predicateOptions = computed(() => graphStats.value?.by_predicate || [])
const keywordOptions = computed(() => graphStats.value?.top_keywords || [])
// 后端解析后的聚焦摘要：跨资料条目、关键词与类别。关键词不是实体，
// 不能靠当前画布里的节点去猜它关联了什么。
const graphFocus = ref(null)
const entitySuggestions = ref([])
let suggestionTimer = null
let suggestionSeq = 0

onBeforeUnmount(() => {
  clearTimeout(suggestionTimer)
  suggestionsCleared()
})

const exhibitions = ref([])
const editingExhibitionId = ref(null)
const curationTheme = ref('')
const curationDescription = ref('')
const curationType = ref('')
const curationRunning = ref(false)
const EXHIBITION_STATUS = { draft: '草稿', published: '已发布', archived: '已归档' }
const EXHIBITION_MOTIFS = new Set(['sea', 'architecture', 'sound', 'heritage', 'mangrove'])

// 空态给几个可直接点用的主题示例：分别对应三类馆藏（地方文献 / 学人档案 / 语言文化），
// 让第一次使用的管理员不必从零想主题。
const CURATION_EXAMPLES = ['闽南红砖建筑', '红树林与湿地研究', '闽南语文献导读']

function exhibitionMotif(exhibition) {
  const value = exhibition?.layout?.cover?.motif
  return EXHIBITION_MOTIFS.has(value) ? value : 'heritage'
}

// 类型 -> 颜色。类别色与图谱节点色分开：前者用于资源卡片，后者与 GraphCanvas 共用同一份。
const COLLECTION_TYPE_COLORS = {
  minnan: '#c0392b',
  hongshu: '#2e7d32',
  language: '#1565c0',
  other: '#6b7280',
}
const TYPE_COLORS = { ...COLLECTION_TYPE_COLORS, ...GRAPH_TYPE_COLORS }

function colorOf(kind) {
  return TYPE_COLORS[kind] || graphColorOf(kind)
}

const { error, run } = useAsyncGuard('操作失败')
// 列表失败必须独立留存：图谱统计、展线等请求随后也会调用 `run`，共用一份
// error 时后发请求会把列表错误清空，页面显示成「暂无特藏资料」。
const { loading: itemsLoading, error: itemsError, run: runItems } = useAsyncGuard('操作失败')
const pageError = computed(() => error.value || itemsError.value)

async function loadTypes() {
  const data = await run(() => api.listTypes())
  if (Array.isArray(data)) types.value = data
}

/** 列表会被翻页与改筛选连续重发，慢响应不能把新页覆盖回旧页。 */
async function loadItems() {
  // 翻页、筛选或刷新后勾选状态不再对应同一批行；不要静默保留。
  selectedIds.value = []
  const data = await runItems(
    () =>
      api.searchItems({
        q: keyword.value,
        collection_type: itemsTypeFilter.value,
        status: tab.value === 'manage' && auth.isAdmin ? itemsStatusFilter.value : 'active',
        page: page.value,
        size: size.value,
      }),
    { latest: true, latestKey: 'items' },
  )
  if (data) {
    total.value = data.total || 0
    // 删除末页最后一条后页码会越界；夹到最后一页再取一次。
    const pages = Math.max(1, Math.ceil(total.value / size.value))
    if (page.value > pages) {
      page.value = pages
      return loadItems()
    }
    items.value = data.items || []
  }
}

/** 改筛选条件前先回到第 1 页：否则新结果只有 1 页时，停在第 3 页会什么都看不到。 */
async function applyFilters() {
  page.value = 1
  await loadItems()
  scrollToItems()
}

async function resetFilters() {
  keyword.value = ''
  itemsTypeFilter.value = ''
  itemsStatusFilter.value = 'active'
  page.value = 1
  await loadItems()
  scrollToItems()
}

async function goToPage(delta) {
  page.value = Math.max(1, page.value + delta)
  await loadItems()
  scrollToItems()
}

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))

/** 869 页靠点「下一页」是走不完的 —— 必须能直接跳到某一页。 */
async function jumpToPage(value) {
  const target = Number(value)
  if (!Number.isFinite(target) || target <= 0) return
  page.value = Math.min(Math.round(target), totalPages.value)
  await loadItems()
  scrollToItems()
}

async function changeSize(value) {
  size.value = Number(value)
  page.value = 1
  await loadItems()
  scrollToItems()
}

/** 翻页后回到展柜顶部：否则读者停在页脚，看到的是新一页的末尾。 */
async function scrollToItems() {
  await nextTick()
  itemsSection.value?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
}

function startCreateResource() {
  editingItemId.value = null
  resourceForm.value = emptyResourceForm()
  resourceError.value = ''
  resourceDialogOpen.value = true
}

async function startEditResource(item) {
  const fullItem = await run(() => api.getItem(item.id), {
    latest: true,
    latestKey: 'resource-edit',
  })
  if (!fullItem) return
  editingItemId.value = item.id
  resourceForm.value = {
    ...emptyResourceForm(),
    ...fullItem,
    keywords: Array.isArray(fullItem.keywords)
      ? fullItem.keywords.join('，')
      : fullItem.keywords && typeof fullItem.keywords === 'object'
        ? JSON.stringify(fullItem.keywords)
        : '',
  }
  resourceError.value = ''
  resourceDialogOpen.value = true
}

function closeResourceDialog() {
  if (savingItem.value) return
  resourceDialogOpen.value = false
  resourceError.value = ''
}

async function saveResource() {
  const form = resourceForm.value
  if (!form.title.trim()) {
    resourceError.value = '请填写资料题名'
    return
  }
  savingItem.value = true
  resourceError.value = ''
  try {
    let keywords = form.keywords
      .split(/[，,、]/)
      .map((word) => word.trim())
      .filter(Boolean)
    if (editingItemId.value && form.keywords.trim().startsWith('{')) {
      try {
        keywords = JSON.parse(form.keywords)
      } catch {
        resourceError.value = '结构化关键词 JSON 格式无效'
        return
      }
    }
    const payload = {
      ...form,
      title: form.title.trim(),
      keywords,
    }
    if (editingItemId.value) {
      await api.updateItem(editingItemId.value, payload)
      notice.value = '资料已更新，题名、责任者或正文变化后请重建关系'
    } else {
      await api.createItem(payload)
      notice.value = '资料已创建。'
    }
    resourceDialogOpen.value = false
    editingItemId.value = null
    resourceForm.value = emptyResourceForm()
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    resourceError.value = extractErrorMessage(e, '保存资料失败')
  } finally {
    savingItem.value = false
  }
}

function toggleSelect(id) {
  const index = selectedIds.value.indexOf(id)
  if (index >= 0) selectedIds.value.splice(index, 1)
  else selectedIds.value.push(id)
}

function toggleSelectAll() {
  selectedIds.value = pageAllSelected.value ? [] : items.value.map((item) => item.id)
}

function clearSelection() {
  selectedIds.value = []
}

async function runBatch(itemsToRun, action) {
  let ok = 0
  let fail = 0
  for (let index = 0; index < itemsToRun.length; index += 8) {
    const chunk = itemsToRun.slice(index, index + 8)
    const results = await Promise.allSettled(chunk.map((item) => action(item)))
    for (const result of results) {
      if (result.status === 'fulfilled') ok += 1
      else fail += 1
    }
  }
  return { ok, fail }
}

async function doBatchStatus(status) {
  const targets = selectedItems.value.filter((item) =>
    status === 'archived' ? item.status !== 'archived' : item.status === 'archived',
  )
  if (!targets.length) return
  batchBusy.value = true
  error.value = ''
  notice.value = ''
  try {
    const { ok, fail } = await runBatch(targets, (item) => api.updateItemStatus(item.id, status))
    clearSelection()
    await loadItems()
    await loadGraphStats()
    notice.value = `${status === 'archived' ? '归档' : '恢复'}完成：成功 ${ok} 条${fail ? `，失败 ${fail} 条` : ''}。`
    if (fail) error.value = '部分资料更新状态失败，请重试或检查数据。'
  } finally {
    batchBusy.value = false
  }
}

async function doBatchDelete() {
  const targets = [...selectedItems.value]
  if (!targets.length) return
  batchBusy.value = true
  error.value = ''
  notice.value = ''
  try {
    const { ok, fail } = await runBatch(targets, (item) => api.deleteItem(item.id))
    clearSelection()
    await loadItems()
    await loadGraphStats()
    notice.value = `删除完成：成功 ${ok} 条${fail ? `，失败 ${fail} 条` : ''}。`
    if (fail) error.value = '部分资料删除失败，请重试或检查数据。'
  } finally {
    batchBusy.value = false
  }
}

function confirmBatchArchive() {
  const count = selectedActiveCount.value
  if (!count) return
  askConfirm(
    '批量归档',
    `确定归档所选 ${count} 条正常资料？归档后不参与公开检索、图谱与策展，正文、关系与向量保留，可随时恢复。`,
    () => doBatchStatus('archived'),
  )
}

function confirmBatchRestore() {
  const count = selectedArchivedCount.value
  if (!count) return
  askConfirm('批量恢复', `确定恢复所选 ${count} 条归档资料？恢复后会重新出现在公开检索与图谱中。`, () =>
    doBatchStatus('completed'),
  )
}

function confirmBatchDelete() {
  const count = selectedItems.value.length
  if (!count) return
  askConfirm(
    '批量删除',
    `确定永久删除所选 ${count} 条资料？其语义索引与关系数据会一并删除，不可恢复。`,
    doBatchDelete,
  )
}

async function extractResource(item) {
  extractingItemId.value = item.id
  error.value = ''
  try {
    const result = await api.extractItem(item.id)
    notice.value = `「${item.title}」已生成 ${result?.triples ?? 0} 条关系`
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '关系重建失败')
  } finally {
    extractingItemId.value = null
  }
}

async function removeResource(item) {
  askConfirm('删除资料', `确定删除「${item.title}」？该资料的语义索引与关系数据将一并删除`, () =>
    doRemoveResource(item),
  )
}

async function doRemoveResource(item) {
  error.value = ''
  try {
    await api.deleteItem(item.id)
    notice.value = '资料及其关联数据已删除。'
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '删除资料失败')
  }
}

function viewResource(item) {
  detailItemId.value = item.id
}

function archiveResource(item) {
  askConfirm(
    '归档资料',
    `确定归档「${item.title}」？归档后不会出现在公开检索、图谱与策展中，正文、关系和向量会保留，可随时恢复。`,
    () => doSetItemStatus(item, 'archived'),
  )
}

function restoreResource(item) {
  askConfirm('恢复资料', `确定恢复「${item.title}」？恢复后会重新出现在公开检索与图谱中。`, () =>
    doSetItemStatus(item, 'completed'),
  )
}

async function doSetItemStatus(item, status) {
  error.value = ''
  notice.value = ''
  try {
    await api.updateItemStatus(item.id, status)
    notice.value = status === 'archived' ? '资料已归档。' : '资料已恢复。'
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '更新资料状态失败')
  }
}

/** 切展区时同步 URL；深链与刷新都回到同一个展区。 */
function syncTab(name, { dropItem = false } = {}) {
  tab.value = name
  if (!router || !route) return
  const query = { ...(route.query || {}), tab: name }
  if (dropItem) delete query.item
  const sameTab = route?.query?.tab === name
  const itemDropped = !dropItem || !route?.query?.item
  if (sameTab && itemDropped) return
  router.replace({ query })
}

/** 图谱聚焦也进 URL：刷新、分享与浏览器后退才能复原同一个实体/关键词。 */
function syncGraphScope({ subject = '', keyword = '' } = {}) {
  if (!router || !route) return
  const query = { ...(route.query || {}), tab: 'graph' }
  if (subject) query.subject = subject
  else delete query.subject
  if (keyword) query.keyword = keyword
  else delete query.keyword
  router.replace({ query })
}

function openTab(name) {
  syncTab(name)
  if (name === 'items') {
    // 管理端的归档筛选不能泄漏到公开展柜。
    itemsStatusFilter.value = 'active'
    loadItems()
  } else if (name === 'manage') {
    loadItems()
  } else if (name === 'graph') loadGraph()
  else if (name === 'curation') loadExhibitions()
}

watch(
  () => route?.query?.tab,
  (value) => {
    const next = String(value || 'items')
    if (!TAB_NAMES.includes(next)) return
    if (next === 'manage' && !auth.isAdmin) return
    if (next === tab.value) return
    tab.value = next
    if (next === 'items') {
      itemsStatusFilter.value = 'active'
      loadItems()
    } else if (next === 'manage') {
      loadItems()
    } else if (next === 'graph') loadGraph()
    else if (next === 'curation') loadExhibitions()
  },
)

// 浏览器前进/后退与分享链接都只改 URL，抽展必须跟着 URL 开合。
watch(
  () => route?.query?.item,
  (value) => {
    const target = Number(value)
    const next = Number.isFinite(target) && target > 0 ? target : null
    if (next === detailItemId.value) return
    detailItemId.value = next
  },
)

async function runSemantic() {
  if (!semanticQuery.value.trim()) return
  const data = await run(() => api.semanticSearch(semanticQuery.value.trim(), 8), {
    latest: true,
    latestKey: 'semantic',
  })
  if (data) {
    semanticHits.value = data.items || []
    semanticEmpty.value = semanticHits.value.length === 0
  }
}

function clearSemantic() {
  semanticQuery.value = ''
  semanticHits.value = []
  semanticEmpty.value = false
}

/** 向量库里的正文以 `[题名]` 开头；结果列表再重复一遍题名只是噪音。 */
function snippetOf(hit) {
  const text = String(hit?.snippet || '').trim()
  const title = String(hit?.title || '').trim()
  return title && text.startsWith(`[${title}]`) ? text.slice(title.length + 2).trim() : text
}

let graphSeq = 0
let exhibitionsSeq = 0

async function loadGraph() {
  const ticket = ++graphSeq
  graphLoading.value = true
  const params = { limit: edgeLimit.value }
  if (graphTypeFilter.value) params.collection_type = graphTypeFilter.value
  if (predicateFilter.value) params.predicate = predicateFilter.value
  if (keywordFilter.value.trim()) params.keyword = keywordFilter.value.trim()
  else if (subjectFilter.value.trim()) params.subject = subjectFilter.value.trim()
  const data = await run(() => api.getGraph(params), { latest: true, latestKey: 'graph' })
  if (ticket !== graphSeq) return data
  if (data) {
    graph.value = data
    graphFocus.value = data.focus || null
    // 实体的自我网络用画布的「聚焦」再收一层；关键词模式不能这么做 ——
    // 关键词只连到各资料主体，收成 1 跳会把实体之间的关系全部藏起来。
    focusNodeId.value = ''
    await nextTick()
    if (data.focus?.type === 'entity' && data.focus.node_id) {
      focusNodeId.value = data.focus.node_id
    }
  }
  graphLoading.value = false
  return data
}

/** 聚焦实体。后端会做简繁/别名解析，并把跨资料摘要一并返回。 */
async function focusSubject(name) {
  const value = String(name || '').trim()
  if (!value) return
  subjectFilter.value = value
  keywordFilter.value = ''
  syncGraphScope({ subject: value })
  const data = await loadGraph()
  if (!data) return
  if (graphFocus.value && !graphFocus.value.matched) {
    error.value = `没有找到「${value}」的关系或资料，请换一个实体名。`
  } else {
    error.value = ''
  }
}

/** 聚焦关键词：走独立的关键词星形，不依赖实体是否存在。 */
async function focusKeyword(keyword) {
  const value = String(keyword || '').trim()
  if (!value) return
  keywordFilter.value = value
  subjectFilter.value = ''
  syncGraphScope({ keyword: value })
  const data = await loadGraph()
  if (data) error.value = ''
}

/** 独立展厅没有应用侧栏，必须提供明确的返回入口。 */
function backToLibrary() {
  if (router) router.push({ name: 'chat' })
}

/** 游客的登录入口：沿用 `/chat?login=1` 拉起登录框的既有路径。 */
function goLogin() {
  if (router) router.push({ name: 'chat', query: { login: '1' } })
}

function onKeywordInput() {
  // 关键词与实体是两种互斥的聚焦方式，后端同时收到会返回 422。
  subjectFilter.value = ''
}

function onSubjectInput() {
  keywordFilter.value = ''
  suggestEntities()
}

function clearSubject() {
  subjectFilter.value = ''
  keywordFilter.value = ''
  graphFocus.value = null
  focusNodeId.value = ''
  entitySuggestions.value = []
  suggestionSeq += 1
  error.value = ''
  syncGraphScope()
  loadGraph()
}

function suggestionsCleared() {
  suggestionSeq += 1
  entitySuggestions.value = []
}

/** 输入实体名时给出候选。没有它，用户只能凭记忆手打全名与简繁写法。 */
function suggestEntities() {
  clearTimeout(suggestionTimer)
  const value = subjectFilter.value.trim()
  if (!value) {
    suggestionsCleared()
    return
  }
  const ticket = ++suggestionSeq
  suggestionTimer = setTimeout(async () => {
    try {
      const data = await api.getEntitySuggestions(value, 8)
      if (ticket === suggestionSeq && Array.isArray(data)) entitySuggestions.value = data
    } catch {
      // 候选是辅助功能，失败不打断主流程
    }
  }, 220)
}

async function loadGraphStats() {
  const data = await run(() => api.getGraphStats(), { latest: true, latestKey: 'stats' })
  if (data) graphStats.value = data
}

async function loadExhibitions() {
  const ticket = ++exhibitionsSeq
  exhibitionsLoading.value = true
  const data = await run(() => api.listExhibitions({ includeUnpublished: auth.isAdmin }), {
    latest: true,
    latestKey: 'exhibitions',
  })
  if (ticket !== exhibitionsSeq) return
  if (Array.isArray(data)) exhibitions.value = data
  exhibitionsLoading.value = false
}

/** 从别处跳进图谱看某个实体时，先清掉关系/类别筛选，展示它的全部关系。 */
function clearGraphScopeFilters() {
  predicateFilter.value = ''
  graphTypeFilter.value = ''
}

function openExhibitionPage(exhibition) {
  if (exhibition?.id) router.push({ name: 'exhibition', params: { id: exhibition.id } })
}

function openExhibitionEditor(exhibition) {
  if (exhibition?.id) editingExhibitionId.value = exhibition.id
}

async function handleExhibitionSaved() {
  notice.value = '展览已保存。'
  await loadExhibitions()
}

async function makeExhibition() {
  curationRunning.value = true
  try {
    const data = await run(() =>
      api.createExhibition({
        theme: curationTheme.value.trim(),
        description: curationDescription.value.trim(),
        collection_type: curationType.value || null,
        stop_count: 6,
      }),
    )
    if (data) {
      notice.value = '策展草稿已生成，请审核章节、展项与来源后发布。'
      await loadExhibitions()
      openExhibitionPage(data)
    }
  } finally {
    curationRunning.value = false
  }
}

function exhibitionStatusLabel(value) {
  return EXHIBITION_STATUS[value] || value || '草稿'
}

async function setExhibitionStatus(exhibition, status) {
  if (!exhibition) return
  const data = await run(() => api.updateExhibitionStatus(exhibition.id, status))
  if (data) {
    notice.value = `「${data.title}」已转为${exhibitionStatusLabel(data.status)}。`
    await loadExhibitions()
  }
}

async function removeExhibition(exhibition) {
  if (!exhibition) return
  askConfirm('删除展线', `确定删除展线「${exhibition.title}」？此操作不可撤销`, () =>
    doRemoveExhibition(exhibition),
  )
}

async function doRemoveExhibition(exhibition) {
  const data = await run(() => api.deleteExhibition(exhibition.id))
  if (data) {
    notice.value = '展线已删除。'
    await loadExhibitions()
  }
}

/**
 * 建立语义索引。
 *
 * 开放数据导入只写 SQLite 行，索引必须显式触发；新条目因此可能暂时无法参与语义检索。
 */
function reindexAll() {
  // 全部已索引时是一次全量重建（约 25 分钟），必须先确认；只补未索引条目则直接执行。
  if (unindexedCount.value === 0) {
    askConfirm(
      '重建语义索引',
      '全部资料都已建立索引。重建会逐条重新计算嵌入，耗时较长并占用嵌入服务，继续？',
      () => doReindex(true),
    )
    return
  }
  doReindex(false)
}

async function doReindex(force) {
  reindexing.value = true
  notice.value = ''
  try {
    // 全部条目已索引时按钮语义是“重建”，必须让后端真的重做，而不是只筛未索引行。
    const result = await api.reindexSpecial({ force })
    const done = result?.indexed ?? 0
    const failed = result?.errors ?? 0
    notice.value = `已建立语义索引 ${done} 条` + (failed ? `，失败 ${failed} 条（可重试）` : '') + '。'
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = extractErrorMessage(e, '建立索引失败')
  } finally {
    reindexing.value = false
  }
}

async function rebuildAll() {
  const scope = graphTypeFilter.value || '全部活跃资料'
  askConfirm(
    '重建关系',
    `将重建「${scope}」的关系。学人档案按固定规则重建，其余资料将重新生成关系；` +
      '归档资料不会处理。该操作可能耗时并产生调用费用，继续？',
    doRebuildAll,
  )
}

async function doRebuildAll() {
  await run(() => api.rebuildGraph(graphTypeFilter.value))
  await loadGraph()
  await loadGraphStats()
}

// 详情与图谱联动

/** 抽展与 URL 同步：链接可分享，刷新与浏览器前进后退都能回到同一条档案。 */
function syncItemQuery(id, { push = false } = {}) {
  if (!router || !route) return
  const current = String(route.query?.item || '')
  const next = id ? String(id) : ''
  if (current === next) return
  const query = { ...(route.query || {}) }
  if (next) query.item = next
  else delete query.item
  if (push) router.push({ query })
  else router.replace({ query })
}

/**
 * 打开条目详情。
 *
 * 学人档案走独立页面：它有论文列表、关系、同机构学人三块内容，
 * 挤在抽展的窄栏里读起来很累，而独立页面还能收藏、能分享链接。
 * 其他特藏内容量小，抽展就够了。
 */
function openDetail(item) {
  if (!item?.id) return
  if (item.is_scholar) {
    router.push({ name: 'scholar-profile', params: { id: item.id } })
    return
  }
  detailItemId.value = Number(item.id)
  syncItemQuery(item.id, { push: true })
}

/** 语义检索结果只有 id 与摘要；先取一次详情才能判断是否该进学人档案页。 */
async function openSemanticHit(hit) {
  const id = Number(hit?.item_id)
  if (!Number.isFinite(id) || id <= 0) return
  const detail = await run(() => api.getItem(id), {
    latest: true,
    latestKey: 'semantic-open',
  })
  if (detail) openDetail(detail)
}

/** 抽展内前后翻阅：替换当前历史项，不把每一篇都塞进浏览记录。 */
function navigateDetail(item) {
  if (!item?.id) return
  if (item.is_scholar) {
    router.push({ name: 'scholar-profile', params: { id: item.id } })
    return
  }
  detailItemId.value = Number(item.id)
  syncItemQuery(item.id)
}

function closeDetail() {
  detailItemId.value = null
  syncItemQuery(null)
}

/** 从详情抽展进入学人档案页：先关抽展再跳，离开本页时抽展自然卸载。 */
function openScholarProfile(item) {
  if (!item?.id) return
  detailItemId.value = null
  router.push({ name: 'scholar-profile', params: { id: item.id } })
}

/**
 * 学人卡片上显示结构化信息。
 *
 * `description` 本来就是结构化的（`共 184 篇论文；发表年份 2011–2020；主要单位：…`），
 * 直接截断显示会把最有用的两个数字埋在一段话里。这里只做展示解析，
 * 真值以档案页为准。
 */
/** 列表卡片只展示标签型关键词；开放数据导入的 dict 形状交给详情页。 */
function keywordsOf(item) {
  if (!Array.isArray(item.keywords)) return []
  return item.keywords.filter((word) => typeof word === 'string' && word.trim())
}

function paperCountOf(item) {
  const matched = /共\s*(\d+)\s*篇/.exec(item.description || '')
  return matched ? Number(matched[1]) : null
}

function yearRangeOf(item) {
  const matched = /发表年份\s*([\d–\-—~]+)/.exec(item.description || '')
  return matched ? matched[1] : ''
}

function orgsOf(item) {
  const matched = /主要单位[：:]\s*([^；]+)/.exec(item.description || '')
  if (!matched) return []
  return matched[1]
    .split(/[、,，]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

/**
 * 从详情跳到图谱并聚焦该实体。
 *
 * 回归绊线：这里曾在当前已加载的 300 条边里找节点，找不到就报
 * 「图谱中没有找到」。而「厦门大学嘉庚学院」完全可能不在这一批边里 ——
 * 用户点的是「在图谱中聚焦」，得到的却是一句「没有找到」。现在把名字交给
 * 后端重新查询自我网络，跨资料关系由后端保证。
 */
async function focusInGraph(nameOrId) {
  detailItemId.value = null
  syncTab('graph', { dropItem: true })
  clearGraphScopeFilters()
  await focusSubject(nodeName(nameOrId))
}

/** 从条目详情的关键词跳到图谱；必须先关抽展，它盖住了整个页面。 */
async function focusKeywordFromDetail(keyword) {
  detailItemId.value = null
  syncTab('graph', { dropItem: true })
  clearGraphScopeFilters()
  await focusKeyword(keyword)
}

/** 画布内点击实体：重新查询它的全部跨资料关系，而不是在当前子图里做 1 跳。 */
async function focusEntityFromGraph(name) {
  clearGraphScopeFilters()
  await focusSubject(name)
}

/** 画布内点击关键词节点：重新查询关键词星形。 */
async function focusKeywordFromGraph(keyword) {
  clearGraphScopeFilters()
  await focusKeyword(keyword)
}

/** 图谱里点「查看完整档案」：学人进独立档案页，其他条目回到详情抽展。 */
async function openDetailByName(nodeId) {
  const name = nodeName(nodeId)
  if (!name) return
  try {
    // 不限定 collection_type：人物节点可能来自任何特藏类别，先按名称取回再筛。
    const data = await api.searchItems({ q: name, page: 1, size: 20 })
    const matches = (data.items || []).filter((it) => it.creator === name || it.title === name)
    const hit = matches.find((it) => it.is_scholar)
    if (hit) {
      router.push({ name: 'scholar-profile', params: { id: hit.id } })
      return
    }
    if (matches.length) {
      openDetail(matches[0])
      return
    }
    notice.value = `「${name}」暂无独立学人档案，可继续在图谱中查看其关联`
  } catch (e) {
    error.value = extractErrorMessage(e, '打开档案失败')
  }
}

onMounted(async () => {
  // 首屏只要分类字典与第一页资源卡片；图谱统计（约 300 ms）晚一步回填页头，
  // 不阻塞列表出现。串行 await 会把它变成首屏最后一环。
  await Promise.all([loadTypes(), loadItems()])
  loadGraphStats()
  const itemId = Number(route?.query?.item)
  if (Number.isFinite(itemId) && itemId > 0) {
    detailItemId.value = itemId
  }
  if (tab.value === 'graph') {
    const subject = String(route?.query?.subject || '').trim()
    const keyword = String(route?.query?.keyword || '').trim()
    if (subject) {
      subjectFilter.value = subject
      keywordFilter.value = ''
    } else if (keyword) {
      keywordFilter.value = keyword
      subjectFilter.value = ''
    }
    loadGraph()
  } else if (tab.value === 'curation') {
    loadExhibitions()
  }
})
</script>

<template>
  <div class="special-view">
    <header class="page-head">
      <div class="hero-copy">
        <h1>特藏数字人文</h1>
        <p class="hero-subtitle">文化特藏室 · 数字人文数据库</p>
        <p class="sub">收录闽南地方文献、红树学人档案与语言文化资料</p>
        <div class="hero-actions">
          <button class="hero-btn primary" type="button" @click="openTab('items')">浏览特藏</button>
          <button class="hero-btn" type="button" @click="openTab('graph')">知识图谱</button>
          <button class="hero-btn" type="button" @click="openTab('curation')">线上策展</button>
          <button class="hero-btn" type="button" @click="backToLibrary">返回图书馆</button>
          <!-- 独立展厅不套应用侧栏，游客看完特藏没有登录入口；登录框在 /chat 上由
               `?login=1` 拉起，这里沿用同一条路径而不是再造一个登录界面。 -->
          <button v-if="!auth.isAuthenticated" class="hero-btn" type="button" @click="goLogin">登录</button>
        </div>
      </div>
      <div class="head-right">
        <div v-if="graphStats" class="hero-stats">
          <div class="hero-stat">
            <strong>{{ graphStats.items }}</strong
            ><span>条特藏</span>
          </div>
          <div class="hero-stat">
            <strong>{{ graphStats.triples }}</strong
            ><span>条知识关系</span>
          </div>
          <div v-if="graphStats.archived && auth.isAdmin" class="hero-stat muted-stat">
            <strong>{{ graphStats.archived }}</strong
            ><span>条已归档</span>
          </div>
        </div>
        <div v-else class="hero-stats" aria-hidden="true">
          <div class="hero-stat"><strong>—</strong><span>条特藏</span></div>
          <div class="hero-stat"><strong>—</strong><span>条知识关系</span></div>
        </div>
        <!--
          建立索引是整个特藏页的管理操作，所以放在页头而不是某个 tab 的筛选栏里。
          回归绊线：它曾在「知识图谱」tab，而「未索引」标签在「特藏资源」tab 的卡片上，
          问题出现在一个地方、按钮在另一个地方，用户找不到。
          入口必须和它要解决的问题放在一起。
        -->
        <div v-if="auth.isAdmin" class="admin-actions">
          <span v-if="!graphStats" class="muted small">正在读取索引状态…</span>
          <span v-else-if="unindexedCount" class="unindexed">{{ unindexedCount }} 条未建立语义索引</span>
          <span v-else class="indexed-ok">已全部建立语义索引</span>
          <button class="btn btn-secondary btn-sm" :disabled="reindexing || !graphStats" @click="reindexAll">
            <AppIcon name="refresh-cw" :size="13" />
            {{
              reindexing
                ? '建立索引中…'
                : !graphStats
                  ? '索引状态读取中…'
                  : unindexedCount
                    ? '建立语义索引'
                    : '重建语义索引'
            }}
          </button>
        </div>
      </div>
    </header>

    <div v-if="pageError" class="alert" role="alert">{{ pageError }}</div>
    <div v-if="notice" class="notice" role="status">{{ notice }}</div>

    <nav class="tabs dh-tabs" role="group" aria-label="特藏数字人文展区">
      <button
        type="button"
        :aria-pressed="tab === 'items'"
        :class="{ active: tab === 'items' }"
        @click="openTab('items')"
      >
        <span>特藏展厅</span>
      </button>
      <button
        v-if="auth.isAdmin"
        type="button"
        :aria-pressed="tab === 'manage'"
        :class="{ active: tab === 'manage' }"
        @click="openTab('manage')"
      >
        <span>档案管理</span>
      </button>
      <button
        type="button"
        :aria-pressed="tab === 'graph'"
        :class="{ active: tab === 'graph' }"
        @click="openTab('graph')"
      >
        <span>知识图谱</span>
      </button>
      <button
        type="button"
        :aria-pressed="tab === 'curation'"
        :class="{ active: tab === 'curation' }"
        @click="openTab('curation')"
      >
        <span>线上策展</span>
      </button>
    </nav>

    <!-- 特藏资源 -->
    <section v-if="tab === 'items'" ref="itemsSection" class="panel dh-panel">
      <div class="dh-section-head">
        <div>
          <h2>特藏展厅</h2>
          <p class="dh-count">
            {{ itemsLoading && !items.length ? '正在整理藏品…' : `共 ${total} 条藏品` }}
          </p>
        </div>
        <p class="dh-lead">按类别、题名与责任者等浏览馆藏</p>
      </div>

      <div class="dh-search">
        <div class="filters">
          <input
            v-model="keyword"
            aria-label="按题名、责任者或年代检索"
            placeholder="按题名、责任者或年代检索"
            @keyup.enter="applyFilters"
          />
          <select v-model="itemsTypeFilter" aria-label="按类别筛选" @change="applyFilters">
            <option value="">全部类别</option>
            <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
          </select>
          <button class="btn" @click="applyFilters">检索</button>
          <button v-if="keyword || itemsTypeFilter" class="btn ghost" type="button" @click="resetFilters">
            重置
          </button>
        </div>

        <div class="semantic">
          <input
            v-model="semanticQuery"
            aria-label="输入自然语言描述"
            placeholder="输入自然语言描述"
            @keyup.enter="runSemantic"
          />
          <button class="btn ghost" @click="runSemantic">语义检索</button>
        </div>
      </div>

      <p v-if="semanticEmpty" class="muted small">没有匹配的语义结果，换个说法再试。</p>

      <div v-if="semanticHits.length" class="semantic-hits" aria-live="polite">
        <div class="semantic-head">
          <h4>
            语义检索结果<span class="muted small">共 {{ semanticHits.length }} 条</span>
          </h4>
          <button class="btn btn-secondary btn-sm" type="button" @click="clearSemantic">清除结果</button>
        </div>
        <button
          v-for="hit in semanticHits"
          :key="hit.item_id"
          class="hit"
          type="button"
          @click="openSemanticHit(hit)"
        >
          <span class="hit-top">
            <span class="badge badge-solid scv-badge">{{ hit.collection_type || '特藏资料' }}</span>
            <strong>{{ hit.title }}</strong>
            <span v-if="hit.score != null" class="score">{{ Math.round(hit.score * 100) }}% 相关</span>
          </span>
          <span class="hit-snippet">{{ snippetOf(hit) }}</span>
          <span class="hit-more">查看档案 →</span>
        </button>
      </div>

      <div v-if="itemsLoading && !items.length" class="item-grid" aria-hidden="true">
        <div v-for="n in 6" :key="n" class="item-card dh-card skeleton">
          <span class="sk sk-badge"></span>
          <span class="sk sk-title"></span>
          <span class="sk sk-line"></span>
          <span class="sk sk-line short"></span>
        </div>
      </div>
      <p v-else-if="!items.length" class="muted">
        暂无特藏资料<template v-if="auth.isAdmin">可在「档案管理」中新增或导入</template>
      </p>

      <div v-else class="item-grid">
        <article
          v-for="(item, index) in items"
          :key="item.id"
          class="item-card clickable dh-card"
          :style="{
            '--card-accent': colorOf(item.collection_type),
            '--card-delay': `${Math.min(index, 8) * 45}ms`,
          }"
          role="button"
          tabindex="0"
          :aria-label="`查看 ${item.title} 的档案`"
          title="查看完整档案"
          @click="openDetail(item)"
          @keydown.enter="openDetail(item)"
          @keydown.space.prevent="openDetail(item)"
        >
          <div class="dh-card-top">
            <span class="badge badge-solid scv-badge" :style="{ background: colorOf(item.collection_type) }">
              {{ item.collection_type_label }}
            </span>
          </div>
          <h3>{{ item.title }}</h3>
          <p class="meta">
            <span v-if="item.creator">{{ item.creator }}</span>
            <span v-if="item.era">· {{ item.era }}</span>
            <span v-if="item.carrier">· {{ item.carrier }}</span>
          </p>

          <!-- 学人档案：把最有用的两个数字从一段描述里提出来 -->
          <p v-if="paperCountOf(item)" class="highlights">
            <span class="hl"
              ><b>{{ paperCountOf(item) }}</b> 篇论文</span
            >
            <span v-if="yearRangeOf(item)" class="hl">{{ yearRangeOf(item) }}</span>
          </p>
          <!-- 机构与关键词只展示前几个：全量铺开会让同类卡片高度差出几行，底部对不齐 -->
          <p v-if="orgsOf(item).length" class="orgs">
            <span v-for="org in orgsOf(item).slice(0, 3)" :key="org" class="org-chip">{{ org }}</span>
            <span v-if="orgsOf(item).length > 3" class="org-chip">等 {{ orgsOf(item).length }} 项</span>
          </p>
          <p v-if="!paperCountOf(item)" class="desc">{{ item.description || '暂无简介' }}</p>
          <p v-if="!paperCountOf(item) && keywordsOf(item).length" class="orgs dh-keywords">
            <span v-for="word in keywordsOf(item).slice(0, 3)" :key="word" class="org-chip">
              {{ word }}
            </span>
            <span v-if="keywordsOf(item).length > 3" class="org-chip">
              等 {{ keywordsOf(item).length }} 个
            </span>
          </p>
          <footer>
            <span class="card-tags">
              <span v-if="item.triple_count" class="tag">{{ item.triple_count }} 条关系</span>
              <span v-if="auth.isAdmin && !item.is_vectorized" class="tag warn">未建立语义索引</span>
            </span>
            <span class="card-open">查看档案 →</span>
          </footer>
        </article>
      </div>

      <!-- 处理器只写单个方法调用：多语句内联 @click 会被 Prettier 拆行并丢掉分隔符（AGENTS.md §7.3） -->
      <div v-if="total > 8" class="pager">
        <select
          :value="size"
          class="page-size"
          aria-label="每页条数"
          @change="changeSize($event.target.value)"
        >
          <option :value="12">12 条/页</option>
          <option :value="24">24 条/页</option>
          <option :value="48">48 条/页</option>
          <option :value="96">96 条/页</option>
        </select>
        <button :disabled="page <= 1" @click="goToPage(-1)">上一页</button>
        <span class="jump">
          第
          <input
            :value="page"
            class="page-input"
            type="number"
            min="1"
            :max="totalPages"
            aria-label="跳转到页码"
            @change="jumpToPage($event.target.value)"
          />
          / {{ totalPages }} 页
        </span>
        <button :disabled="page >= totalPages" @click="goToPage(1)">下一页</button>
        <span class="muted small">共 {{ total }} 条</span>
      </div>
    </section>

    <!-- 管理能力复用现有管理员 CRUD API；普通读者仍只看到公开资源。 -->
    <section v-if="tab === 'manage' && auth.isAdmin" class="panel dh-panel">
      <div class="dh-section-head">
        <div>
          <h2>档案管理</h2>
        </div>
        <div class="manage-head-actions">
          <p class="dh-lead">维护特藏著录、语义索引与关系记录</p>
          <button class="btn" type="button" @click="startCreateResource">
            <AppIcon name="plus" :size="14" /> 新增资料
          </button>
        </div>
      </div>
      <h3>现有资料（{{ total }}）</h3>
      <div class="filters">
        <input
          v-model="keyword"
          aria-label="按题名、责任者或年代检索"
          placeholder="按题名、责任者或年代检索"
          @keyup.enter="applyFilters"
        />
        <select v-model="itemsTypeFilter" aria-label="按类别筛选" @change="applyFilters">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <select v-model="itemsStatusFilter" aria-label="归档状态" @change="applyFilters">
          <option value="active">正常资料</option>
          <option value="archived">已归档</option>
          <option value="all">全部状态</option>
        </select>
        <button class="btn" type="button" @click="applyFilters">检索</button>
      </div>

      <div
        v-if="items.length"
        class="manage-batch"
        :class="{ 'is-active': selectedIds.length || batchBusy }"
        role="region"
        aria-label="批量操作"
      >
        <label class="manage-select-all">
          <input
            type="checkbox"
            :checked="pageAllSelected"
            :indeterminate="someSelected"
            aria-label="全选本页资料"
            @change="toggleSelectAll"
          />
          全选本页
        </label>
        <span v-if="selectedIds.length" class="selected-count">已选 {{ selectedIds.length }} 条</span>
        <span v-else class="manage-total">共 {{ total }} 条</span>
        <div v-if="selectedIds.length" class="batch-actions">
          <button
            v-if="selectedActiveCount"
            class="btn btn-secondary btn-sm"
            type="button"
            :disabled="batchBusy"
            @click="confirmBatchArchive"
          >
            归档所选（{{ selectedActiveCount }}）
          </button>
          <button
            v-if="selectedArchivedCount"
            class="btn btn-secondary btn-sm"
            type="button"
            :disabled="batchBusy"
            @click="confirmBatchRestore"
          >
            恢复所选（{{ selectedArchivedCount }}）
          </button>
          <button
            class="btn btn-danger btn-sm"
            type="button"
            :disabled="batchBusy"
            @click="confirmBatchDelete"
          >
            删除所选
          </button>
          <button class="btn ghost btn-sm" type="button" :disabled="batchBusy" @click="clearSelection">
            取消选择
          </button>
        </div>
        <span v-if="batchBusy" class="muted small">批量处理中…</span>
      </div>

      <div class="manage-list">
        <div
          v-for="item in items"
          :key="item.id"
          class="manage-row"
          :class="{
            'manage-row--archived': item.status === 'archived',
            'manage-row--selected': selectedIds.includes(item.id),
          }"
        >
          <label class="row-check">
            <input
              type="checkbox"
              :checked="selectedIds.includes(item.id)"
              :disabled="batchBusy"
              :aria-label="`选择 ${item.title}`"
              @change="toggleSelect(item.id)"
            />
          </label>
          <div class="manage-row-copy">
            <strong>{{ item.title }}</strong>
            <span class="manage-status" :class="item.status === 'archived' ? 'archived' : 'active'">
              {{ item.status === 'archived' ? '已归档' : '正常' }}
            </span>
            <p class="muted small">
              {{ item.collection_type_label }} · {{ item.creator || '未填写责任者' }} ·
              {{ item.is_vectorized ? '已建立语义索引' : '未建立语义索引' }}
            </p>
            <p v-if="item.status === 'archived'" class="muted small archive-meta">
              归档于 {{ formatDate(item.archived_at, { empty: '时间未记录' }) }}
              <template v-if="item.archive_reason"> · {{ item.archive_reason }}</template>
              <template v-if="item.has_content_archive"> · 已保留归档前原文</template>
            </p>
          </div>
          <div class="row-actions">
            <template v-if="item.status === 'archived'">
              <button class="btn btn-secondary btn-sm" type="button" @click="viewResource(item)">查看</button>
              <button class="btn btn-primary btn-sm" type="button" @click="restoreResource(item)">
                恢复
              </button>
            </template>
            <template v-else>
              <button class="btn btn-secondary btn-sm" type="button" @click="startEditResource(item)">
                编辑
              </button>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                :disabled="extractingItemId === item.id"
                @click="extractResource(item)"
              >
                {{ extractingItemId === item.id ? '重建中…' : '重建关系' }}
              </button>
              <button class="btn btn-secondary btn-sm" type="button" @click="archiveResource(item)">
                归档
              </button>
            </template>
            <button class="btn btn-danger btn-sm" type="button" @click="removeResource(item)">删除</button>
          </div>
        </div>
        <p v-if="!items.length" class="muted">
          {{ itemsStatusFilter === 'archived' ? '没有已归档的资料' : '没有匹配的资料' }}
        </p>
      </div>
      <!-- 管理列表与展柜共用同一份分页状态；10,417 条只靠「下一页」是走不完的，
           这里同样提供每页大小与跳页（与展柜区一致的控件）。 -->
      <div class="pagination">
        <select
          :value="size"
          class="page-size"
          aria-label="每页条数"
          @change="changeSize($event.target.value)"
        >
          <option :value="12">12 条/页</option>
          <option :value="24">24 条/页</option>
          <option :value="48">48 条/页</option>
          <option :value="96">96 条/页</option>
        </select>
        <button class="btn btn-secondary btn-sm" :disabled="page <= 1" @click="goToPage(-1)">上一页</button>
        <span class="jump">
          第
          <input
            :value="page"
            class="page-input"
            type="number"
            min="1"
            :max="totalPages"
            aria-label="跳转到页码"
            @change="jumpToPage($event.target.value)"
          />
          / {{ totalPages }} 页
        </span>
        <button class="btn btn-secondary btn-sm" :disabled="page >= totalPages" @click="goToPage(1)">
          下一页
        </button>
        <span class="muted small">共 {{ total }} 条</span>
      </div>
    </section>

    <!-- 知识图谱 -->
    <section v-if="tab === 'graph'" class="panel dh-panel">
      <div class="dh-section-head">
        <div>
          <h2>知识图谱</h2>
        </div>
        <p class="dh-lead">展示从资料正文与学人档案中整理出的显式关系</p>
      </div>
      <div class="filters">
        <select v-model="graphTypeFilter" aria-label="图谱资料类别" @change="loadGraph">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <select v-model="predicateFilter" aria-label="按关系类型筛选" @change="loadGraph">
          <option value="">全部关系类型</option>
          <option v-for="p in predicateOptions" :key="p.predicate" :value="p.predicate">
            {{ p.predicate }}（{{ p.count.toLocaleString() }}）
          </option>
        </select>
        <input
          v-model="keywordFilter"
          list="graph-keywords"
          type="search"
          aria-label="按关键词聚焦"
          placeholder="按关键词聚焦"
          @input="onKeywordInput"
          @keyup.enter="loadGraph"
        />
        <datalist id="graph-keywords">
          <option v-for="kw in keywordOptions" :key="kw.name" :value="kw.name">{{ kw.count }}</option>
        </datalist>
        <input
          v-model="subjectFilter"
          list="graph-entities"
          type="search"
          aria-label="按实体聚焦"
          placeholder="按实体聚焦"
          @input="onSubjectInput"
          @keyup.enter="loadGraph"
        />
        <datalist id="graph-entities">
          <option v-for="entity in entitySuggestions" :key="entity.name" :value="entity.name">
            {{ entity.count }}
          </option>
        </datalist>
        <select v-model.number="edgeLimit" aria-label="关系边数上限" @change="loadGraph">
          <option :value="100">100 条边</option>
          <option :value="300">300 条边</option>
          <option :value="600">600 条边</option>
          <option :value="1000">1000 条边</option>
        </select>
        <button class="btn" @click="loadGraph">刷新</button>
        <button v-if="auth.isAdmin" class="btn ghost" @click="rebuildAll">重建关系</button>
      </div>

      <!--
        聚焦摘要：关键词与实体共用同一块区域。它回答的是「这个实体/关键词
        在哪些资料里出现、关联了哪些关键词与类别」—— 这是跨资料关联的落点，
        不是画布上的装饰。
      -->
      <div v-if="graphFocus" class="graph-focus">
        <div class="focus-head">
          <span class="focus-kind">{{ graphFocus.type === 'keyword' ? '关键词' : '实体' }}</span>
          <strong>{{
            graphFocus.type === 'keyword' ? `#${graphFocus.resolved}` : graphFocus.resolved
          }}</strong>
          <span v-if="graphFocus.fuzzy" class="muted small">
            已解析为最接近的实体：{{ graphFocus.requested }}
          </span>
          <span class="muted small">
            {{ graphFocus.item_count }} 条资料 · {{ graphFocus.triple_count }} 条关系
          </span>
          <button class="btn btn-secondary btn-sm" @click="clearSubject">取消聚焦</button>
        </div>
        <p v-if="graphFocus.note" class="muted small">{{ graphFocus.note }}</p>
        <p v-else-if="!graphFocus.matched" class="muted small">
          没有找到与该{{ graphFocus.type === 'keyword' ? '关键词' : '实体' }}相关的资料或关系。
        </p>
        <div v-if="graphFocus.keywords.length" class="focus-row">
          <span class="focus-label">关联关键词：</span>
          <button
            v-for="kw in graphFocus.keywords.slice(0, 12)"
            :key="kw.name"
            class="entry-chip"
            @click="focusKeyword(kw.name)"
          >
            {{ kw.name }}<em>{{ kw.count }}</em>
          </button>
        </div>
        <div v-if="graphFocus.categories.length" class="focus-row">
          <span class="focus-label">资料类别：</span>
          <span v-for="cat in graphFocus.categories" :key="cat.type" class="focus-chip">
            {{ cat.label }} · {{ cat.count }}
          </span>
        </div>
        <div v-if="graphFocus.items.length" class="focus-row">
          <span class="focus-label">命中资料：</span>
          <button
            v-for="item in graphFocus.items.slice(0, 8)"
            :key="item.id"
            class="entry-chip"
            @click="openDetail(item)"
          >
            {{ item.title }}
          </button>
        </div>
        <p v-if="graphFocus.aliases.length" class="muted small">别名：{{ graphFocus.aliases.join('、') }}</p>
      </div>

      <p v-if="graphLoading && !graph.nodes.length" class="muted">正在载入图谱…</p>
      <div v-else-if="!graph.nodes.length" class="muted">
        <template v-if="graphTypeFilter || predicateFilter || subjectFilter || keywordFilter">
          当前筛选没有关系数据，请放宽类别、关系类型或聚焦条件。
        </template>
        <template v-else>
          暂无关系数据<template v-if="auth.isAdmin">可先录入特藏资料，再重建关系</template>
        </template>
      </div>

      <!--
        有数据时的整个分支放在 <template v-else> 里。

        回归绊线：`entry` 与 `GraphCanvas` 若各用一条 `v-if` / `v-else`，中间插入元素会
        偷走 `v-else` 的配对：有数据时 `entry` 显示、画布被隐藏，没数据时反而画布渲染。
        条件整个反了，而构建与 SSR 都发现不了。整段必须用显式的 `<template v-else>` 包住。
      -->
      <template v-else>
        <!--
          先给一个起点：默认子图是关联度最高的若干实体，列出来点一个就展开；
          不要直接甩一张图给读者，否则不知道从哪下手。
        -->
        <div v-if="graphStats" class="entry">
          <span class="entry-label">高频实体：</span>
          <button
            v-for="subject in graphStats.top_subjects.slice(0, 8)"
            :key="subject.name"
            class="entry-chip"
            :class="{ active: subjectFilter === subject.name }"
            @click="focusSubject(subject.name)"
          >
            {{ subject.name }}<em>{{ subject.count }}</em>
          </button>
          <button v-if="subjectFilter" class="btn btn-secondary btn-sm" @click="clearSubject">
            取消聚焦
          </button>
        </div>

        <div v-if="keywordOptions.length" class="entry">
          <span class="entry-label">高频关键词：</span>
          <button
            v-for="kw in keywordOptions.slice(0, 8)"
            :key="kw.name"
            class="entry-chip"
            :class="{ active: keywordFilter === kw.name }"
            @click="focusKeyword(kw.name)"
          >
            #{{ kw.name }}<em>{{ kw.count }}</em>
          </button>
        </div>

        <!--
          重新查询时旧画布会原地滞留：这里把加载态做成半透明 + 角标，
          否则点击实体/换筛选后没有任何反馈，读者不知道点了有没有生效。
        -->
        <div class="graph-wrap" :class="{ refreshing: graphLoading }">
          <GraphCanvas
            :nodes="graph.nodes"
            :edges="graph.edges"
            :focus-node-id="focusNodeId"
            :pin-node-id="graphFocus?.type === 'keyword' ? graphFocus.node_id : ''"
            @select-node="openDetailByName"
            @focus-entity="focusEntityFromGraph"
            @focus-keyword="focusKeywordFromGraph"
            @reset-focus="clearSubject"
          />
          <span v-if="graphLoading" class="graph-loading-tag">正在查询关系…</span>
        </div>
      </template>
    </section>

    <ItemDetailDrawer
      v-if="detailItemId"
      :item-id="detailItemId"
      :is-admin="auth.isAdmin"
      :prev-item="detailPrev"
      :next-item="detailNext"
      @close="closeDetail"
      @navigate="navigateDetail"
      @focus-in-graph="focusInGraph"
      @focus-keyword="focusKeywordFromDetail"
      @open-scholar="openScholarProfile"
    />

    <ExhibitionEditor
      v-if="editingExhibitionId"
      :show="true"
      :exhibition-id="editingExhibitionId"
      @close="editingExhibitionId = null"
      @saved="handleExhibitionSaved"
    />

    <ModalShell
      v-if="resourceDialogOpen"
      :show="true"
      :title="editingItemId ? '编辑特藏资料' : '新增特藏资料'"
      max-width="860px"
      panel-class="dh-modal"
      @close="closeResourceDialog"
    >
      <form class="resource-form resource-form--modal" @submit.prevent="saveResource">
        <label class="wide">题名 *<input v-model="resourceForm.title" required maxlength="200" /></label>
        <label>
          类别
          <select v-model="resourceForm.collection_type">
            <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
          </select>
        </label>
        <label>责任者<input v-model="resourceForm.creator" maxlength="120" /></label>
        <label>年代<input v-model="resourceForm.era" maxlength="60" /></label>
        <label>语言<input v-model="resourceForm.language" maxlength="40" /></label>
        <label>载体<input v-model="resourceForm.carrier" maxlength="40" /></label>
        <label class="wide"
          >来源 URL<input v-model="resourceForm.source_url" maxlength="500" type="url"
        /></label>
        <label class="wide">关键词（逗号分隔）<input v-model="resourceForm.keywords" /></label>
        <label class="wide">简介<textarea v-model="resourceForm.description" rows="3" /></label>
        <label class="wide">正文<textarea v-model="resourceForm.content" rows="8" /></label>
        <p v-if="resourceError" class="notice-banner error wide" role="alert">
          <span class="banner-text">
            <AppIcon name="info" :size="15" />
            <span>{{ resourceError }}</span>
          </span>
        </p>
      </form>
      <template #footer>
        <button class="btn btn-secondary" type="button" :disabled="savingItem" @click="closeResourceDialog">
          取消
        </button>
        <button class="btn btn-dh-primary" type="button" :disabled="savingItem" @click="saveResource">
          {{ savingItem ? '保存中…' : editingItemId ? '保存修改' : '创建资料' }}
        </button>
      </template>
    </ModalShell>

    <!-- 删除资料 / 删除展线 / 重建关系共用的确认框 -->
    <ConfirmDialog
      :show="!!pendingConfirm"
      :title="pendingConfirm?.title || '确认操作'"
      :message="pendingConfirm?.message || ''"
      @confirm="handlePendingConfirm"
      @cancel="pendingConfirm = null"
    />

    <!-- 虚拟策展 -->
    <section v-if="tab === 'curation'" class="panel dh-panel">
      <div class="dh-section-head">
        <div>
          <h2>线上策展</h2>
        </div>
        <p class="dh-lead">
          {{ auth.isAdmin ? '根据策展主题与说明组织章节与参观动线' : '浏览已发布的线上展览' }}
        </p>
      </div>
      <!-- 公开读者只浏览已发布展线；生成入口是管理员能力，未登录时不要给一组无动作的输入框。 -->
      <div v-if="auth.isAdmin" class="curation-form">
        <label>
          策展主题
          <span class="field-hint">可由系统根据藏品提炼主题</span>
          <input v-model="curationTheme" placeholder="如：闽南红砖建筑" maxlength="200" />
        </label>
        <label>
          特藏类别
          <span class="field-hint">限定候选藏品的范围</span>
          <select v-model="curationType">
            <option value="">全部类别</option>
            <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
          </select>
        </label>
        <label class="wide">
          策展说明
          <span class="field-hint">说明希望呈现的线索与目标读者，供组织章节与挑选展项参考</span>
          <textarea
            v-model="curationDescription"
            rows="3"
            maxlength="2000"
            placeholder="如：补充展览的叙事线索、侧重年代或目标读者等"
          />
        </label>
        <div class="form-actions wide">
          <button v-if="auth.isAdmin" class="btn" :disabled="curationRunning" @click="makeExhibition">
            {{ curationRunning ? '生成中…' : '生成策展草稿' }}
          </button>
        </div>
      </div>

      <div class="curation-summary">
        <span>展览目录</span>
        <span class="muted small">共 {{ exhibitions.length }} 档</span>
      </div>

      <p v-if="exhibitionsLoading && !exhibitions.length" class="muted small">正在载入展览…</p>
      <div v-else-if="!exhibitions.length" class="curation-empty">
        <p class="curation-empty-title">
          {{ auth.isAdmin ? '还没有展线，选一个主题开始第一档' : '暂无已发布的展览' }}
        </p>
        <p v-if="auth.isAdmin" class="curation-empty-sub">
          生成的是草稿，可先调整章节与展项，核对无误后再发布。
        </p>
        <div v-if="auth.isAdmin" class="example-row">
          <button
            v-for="theme in CURATION_EXAMPLES"
            :key="theme"
            type="button"
            class="example-chip"
            @click="curationTheme = theme"
          >
            {{ theme }}
          </button>
        </div>
      </div>

      <div v-else class="exhibition-grid">
        <article v-for="ex in exhibitions" :key="ex.id" class="exhibition-card">
          <div class="exhibition-cover dh-motif" :class="`dh-motif--${exhibitionMotif(ex)}`">
            <span class="exhibition-status" :class="ex.status">{{ exhibitionStatusLabel(ex.status) }}</span>
            <span class="exhibition-period">{{ ex.period || '线上策展' }}</span>
          </div>
          <div class="exhibition-card-body">
            <p class="exhibition-theme">{{ ex.theme || '特藏策展' }}</p>
            <h3>{{ ex.title }}</h3>
            <!-- 副题恒渲染并定高两行：没有副题的卡片同样占位，
                 展项统计行在同排卡片间对齐，而不是随副题有无上下浮动 -->
            <p class="exhibition-subtitle">{{ ex.subtitle || '' }}</p>
            <p class="exhibition-meta">
              {{ (ex.stops || []).length }} 个展项 · {{ (ex.sections || []).length }} 章 ·
              {{ (ex.sources || []).length }} 项来源
            </p>
            <div v-if="ex.tags?.length" class="exhibition-tags">
              <span v-for="tag in ex.tags.slice(0, 4)" :key="tag">{{ tag }}</span>
            </div>
            <div class="exhibition-card-actions">
              <button class="btn btn-primary btn-sm" type="button" @click="openExhibitionPage(ex)">
                进入展览
              </button>
              <template v-if="auth.isAdmin">
                <button class="btn btn-secondary btn-sm" type="button" @click="openExhibitionEditor(ex)">
                  编辑
                </button>
                <button
                  v-if="ex.status === 'draft'"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="setExhibitionStatus(ex, 'published')"
                >
                  发布
                </button>
                <button
                  v-else-if="ex.status === 'published'"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="setExhibitionStatus(ex, 'draft')"
                >
                  转为草稿
                </button>
                <button
                  v-if="ex.status === 'archived'"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="setExhibitionStatus(ex, 'draft')"
                >
                  恢复
                </button>
                <button
                  v-else
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="setExhibitionStatus(ex, 'archived')"
                >
                  归档
                </button>
                <button class="btn btn-danger btn-sm" type="button" @click="removeExhibition(ex)">
                  删除
                </button>
              </template>
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}

.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-1);
}

.sub {
  color: var(--color-text-muted);
  margin: 0;
  font-size: var(--text-sm);
}

/* 页签的容器与按钮都走共享的 `.tabs`（style.css），本页无需覆盖任何一项。 */
.filters,
.semantic {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}

.filters input,
.semantic input {
  flex: 1;
  min-width: 200px;
}

input,
select {
  padding: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
}

.item-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: var(--space-4);
}

.manage-row,
.row-actions,
.form-actions,
.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.manage-head-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.manage-head-actions .dh-lead {
  margin: 0;
}

.manage-batch {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  min-height: 38px;
  padding: 5px 13px;
  border-top: 1px solid var(--dh-line);
  border-bottom: 1px solid var(--dh-line);
  background: transparent;
  transition: background var(--transition-fast);
}

.manage-batch.is-active {
  background: var(--dh-field);
}

.manage-total {
  margin-left: auto;
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}

.manage-select-all,
.row-check {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--text-sm);
  color: var(--dh-ink-soft);
  cursor: pointer;
}

.manage-select-all input,
.row-check input {
  width: 16px;
  height: 16px;
  accent-color: var(--dh-accent);
  cursor: pointer;
}

.selected-count {
  color: var(--dh-accent);
  font-size: var(--text-sm);
  font-weight: 600;
}

.batch-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-left: auto;
}

.manage-list {
  border-top: 0;
}

.manage-row {
  /* 与批量栏的 13px 内边距 + 7px 勾选间距对齐，复选框和文字才在同一条竖线上。 */
  padding: var(--space-3) 13px;
  border-bottom: 1px solid var(--dh-line);
  align-items: flex-start;
  gap: 7px;
}

.manage-row-copy {
  flex: 1;
  min-width: 0;
}

.manage-row p {
  margin: var(--space-1) 0 0;
}

.manage-row--archived {
  opacity: 0.82;
}

/* 选中状态只由复选框表达；整行铺底会像一层阴影，压住行内容。 */

.manage-status {
  display: inline-flex;
  margin-left: 8px;
  padding: 1px 8px;
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: 600;
}

.manage-status.active {
  background: var(--color-success-bg);
  color: var(--color-success-text);
}

.manage-status.archived {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.archive-meta {
  max-width: 760px;
}

.resource-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-5);
}

.resource-form--modal {
  margin-bottom: 0;
}

.resource-form label {
  display: grid;
  gap: var(--space-1);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.resource-form input,
.resource-form textarea,
.resource-form select {
  width: 100%;
  font: inherit;
}

.resource-form textarea {
  resize: vertical;
}

.resource-form .wide {
  grid-column: 1 / -1;
}

.form-actions {
  justify-content: flex-start;
}

.pagination {
  justify-content: center;
  flex-wrap: wrap;
  padding: var(--space-4) 0;
}

@media (max-width: 640px) {
  .resource-form {
    grid-template-columns: 1fr;
  }

  .resource-form .wide {
    grid-column: auto;
  }

  .manage-row {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .manage-row-copy {
    flex-basis: calc(100% - 49px);
  }

  .row-actions {
    width: 100%;
    justify-content: flex-start;
    flex-wrap: wrap;
    padding-left: 23px;
  }

  .manage-head-actions {
    width: 100%;
    justify-content: space-between;
  }

  .batch-actions {
    width: 100%;
    margin-left: 0;
  }
}

/* 图谱入口：给读者一个明确的起点 */
.entry {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--color-surface);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
}

.entry-label {
  font-size: 12.5px;
  color: var(--color-text-muted);
  margin-right: 2px;
}

/* 重新查询时旧画布滞留的降透明 + 角标反馈；pointer-events 防止点到过期节点 */
.graph-wrap {
  position: relative;
}

.graph-wrap.refreshing {
  opacity: 0.55;
  pointer-events: none;
}

.graph-loading-tag {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 5;
  padding: 4px 12px;
  border-radius: var(--dh-radius);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  font-size: 12px;
  box-shadow: var(--shadow-sm);
}

.entry-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  font-size: 12.5px;
  background: var(--color-bg);
  border: 1px solid var(--color-border-light);
  border-radius: 13px;
  cursor: pointer;
  color: var(--color-text-secondary);
}

.entry-chip:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.entry-chip.active {
  background: var(--color-primary-strong);
  border-color: var(--color-primary-text);
  color: #fff;
}

.entry-chip em {
  font-style: normal;
  font-size: 11px;
  opacity: 0.72;
}

/* 分页：869 页必须能跳 */
.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-4);
  font-size: 13px;
}

.page-size {
  padding: 5px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  font-size: 12.5px;
}

.jump {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--color-text-secondary);
}

.page-input {
  width: 62px;
  padding: 5px 7px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  text-align: center;
  font-size: 12.5px;
}

/* 学人卡片：把论文数与单位提出来 */
.highlights {
  display: flex;
  gap: var(--space-2);
  margin: 0 0 6px;
}

.hl {
  font-size: 12px;
  color: var(--color-text-secondary);
  background: var(--color-bg);
  border-radius: 10px;
  padding: 2px 9px;
}

.hl b {
  color: var(--color-primary-text);
  font-size: 13px;
}

.orgs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin: 0;
}

.org-chip {
  font-size: 11.5px;
  color: var(--color-text-muted);
  border: 1px solid var(--color-border-light);
  border-radius: 9px;
  padding: 1px 7px;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.head-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}

.admin-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.indexed-ok {
  font-size: var(--text-xs);
  color: var(--color-success);
}

.unindexed {
  font-size: var(--text-xs);
  color: var(--color-warning);
  align-self: center;
}

.notice {
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--color-bg);
  border-left: 3px solid var(--color-success);
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.item-card.clickable {
  cursor: pointer;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
}

.item-card.clickable:hover {
  border-color: var(--color-primary-text);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.07);
}

.item-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  background: var(--color-surface);
}

.item-card h3 {
  margin: var(--space-2) 0;
  font-size: var(--text-base);
}

.item-card .meta,
.item-card .desc {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  margin: var(--space-1) 0;
}

.item-card footer {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

/* 特藏标签的默认底色。形状走共享的 `.badge badge-solid`（style.css），
   有色的那几处由内联 style 覆盖本条。 */
.scv-badge {
  background: #6b7280;
}

.tag {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 1px var(--space-2);
}

.tag.warn {
  color: var(--color-warning-text);
  border-color: var(--color-warning);
}

.curation-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}

.curation-form label {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

/* 浏览器默认的 2px 内边距会让 placeholder 贴边、看着被裁掉一半 */
.curation-form input,
.curation-form textarea,
.curation-form select {
  width: 100%;
  min-width: 0;
  font: inherit;
  padding: 8px 10px;
}

.curation-form input::placeholder,
.curation-form textarea::placeholder {
  color: var(--dh-ink-soft);
}

.curation-form textarea {
  resize: vertical;
}

.curation-form .wide {
  grid-column: 1 / -1;
}

.curation-form .field-hint {
  font-size: var(--text-xs);
  color: var(--dh-ink-soft);
}

.curation-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-8) var(--space-4);
  border: 1px dashed var(--dh-line);
  border-radius: var(--dh-radius);
  text-align: center;
}

.curation-empty-title {
  margin: 0;
  color: var(--dh-ink);
  font-size: var(--text-base);
}

.curation-empty-sub {
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
}

.example-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.example-chip {
  padding: 5px 14px;
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  background: var(--dh-surface);
  color: var(--dh-ink);
  font-size: var(--text-sm);
  cursor: pointer;
  transition:
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.example-chip:hover {
  border-color: var(--dh-accent);
  color: var(--dh-accent);
}

.curation-summary {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin: 2px 0 14px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--dh-line);
  font-size: 13px;
  color: var(--dh-ink-soft);
}

.exhibition-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 18px;
}

.exhibition-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  background: var(--dh-surface);
}

.exhibition-cover {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 8px;
  min-height: 126px;
  padding: 12px 14px;
  color: #f7f1e5;
}

.exhibition-status {
  padding: 2px 8px;
  border: 1px solid rgb(247 241 229 / 28%);
  background: rgb(0 0 0 / 12%);
  font-size: 10.5px;
}

.exhibition-status.draft {
  color: #f0d9b5;
}

.exhibition-status.archived {
  color: rgb(247 241 229 / 62%);
}

.exhibition-period {
  color: rgb(247 241 229 / 62%);
  font-size: 11px;
}

.exhibition-card-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 5px;
  padding: 16px;
}

.exhibition-theme {
  margin: 0;
  color: var(--dh-accent);
  font-size: 11px;
  letter-spacing: 0.06em;
}

.exhibition-card h3 {
  display: -webkit-box;
  overflow: hidden;
  /* 定高两行：一行题名也占两行，展项统计行在同排卡片间对齐 */
  min-height: 2.9em;
  margin: 0;
  font-family: 'Noto Serif SC', 'Source Han Serif SC', 'Songti SC', 'SimSun', Georgia, serif;
  font-size: 1.08rem;
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.exhibition-subtitle {
  display: -webkit-box;
  overflow: hidden;
  /* 定高两行：无副题的卡片由空元素占位，下方的统计行不随副题有无浮动 */
  min-height: 3.3em;
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: 12.5px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.exhibition-meta {
  overflow: hidden;
  margin: 2px 0 0;
  color: var(--dh-ink-soft);
  font-size: 11.5px;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.exhibition-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 5px;
}

.exhibition-tags span {
  padding: 1px 6px;
  border: 1px solid var(--dh-line);
  color: var(--dh-ink-soft);
  font-size: 10.5px;
}

.exhibition-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--dh-line);
}

@media (max-width: 640px) {
  .exhibition-grid {
    grid-template-columns: 1fr;
  }

  .curation-form {
    grid-template-columns: 1fr;
  }
}

/* 图谱聚焦摘要：关键词与实体共用 */
.graph-focus {
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--color-surface);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
}

.focus-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.focus-kind {
  font-size: 11px;
  padding: 1px 8px;
  border-radius: 9px;
  background: var(--color-bg);
  color: var(--color-text-secondary);
}

.focus-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: var(--space-2);
  font-size: 12.5px;
}

.focus-label {
  color: var(--color-text-muted);
}

.focus-chip {
  font-size: 11.5px;
  padding: 1px 8px;
  border-radius: 9px;
  background: var(--color-bg);
  color: var(--color-text-secondary);
}

.alert {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-error-bg);
  border: 1px solid var(--color-error);
  color: var(--color-error);
  margin-bottom: var(--space-4);
}

.semantic-hits {
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  margin-bottom: var(--space-4);
}

.semantic-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: 4px;
}

.semantic-head h4 {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0;
}

.hit {
  display: block;
  width: 100%;
  padding: 10px 0;
  border: 0;
  border-bottom: 1px solid var(--color-border);
  background: none;
  font: inherit;
  text-align: left;
  color: inherit;
  cursor: pointer;
}

.hit:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.hit:hover .hit-more,
.hit:focus-visible .hit-more {
  color: var(--color-primary-text);
}

.hit:focus-visible {
  outline: 2px solid var(--color-primary-text);
  outline-offset: 2px;
}

.hit-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.hit-snippet {
  display: -webkit-box;
  margin-top: 4px;
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.hit-more {
  display: inline-block;
  margin-top: 4px;
  color: var(--color-text-muted);
  font-size: 11.5px;
  transition: color 0.18s ease;
}

.score {
  margin-left: auto;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

@media (max-width: 1023px) {
  .curation-form {
    grid-template-columns: 1fr;
  }

  .curation-form .wide {
    grid-column: auto;
  }
}

/* ============================================================
   数字人文展厅皮肤
   页面骨架与交互不变，只把「资源列表 + 工具页」重述为
   「展厅 / 检索 / 图谱 / 策展」四段式的数字人文平台。
   ============================================================ */

.special-view {
  /* dh 色板正典在 style.css（亮暗两套）；本页与学人/展览页共用同一族。 */
  max-width: 1360px;
  padding: 28px 36px var(--space-8);
  margin: 0 auto;
  color: var(--dh-ink);
  background: radial-gradient(circle at 10% 0%, rgba(164, 123, 69, 0.1), transparent 34%), var(--dh-paper);
  border-radius: 6px;
}

/* ---- 展厅门厅 ---- */
.page-head {
  position: relative;
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: var(--space-6);
  overflow: hidden;
  padding: 34px 38px;
  margin-bottom: var(--space-4);
  color: #f7f1e5;
  background:
    radial-gradient(circle at 88% 12%, rgba(181, 72, 58, 0.32), transparent 44%),
    linear-gradient(120deg, var(--dh-hero), var(--dh-hero-2));
  border: 1px solid rgba(247, 241, 229, 0.1);
  border-radius: 4px;
  box-shadow: 0 20px 46px -34px rgba(0, 0, 0, 0.7);
}

.page-head::before {
  content: '';
  position: absolute;
  inset: 12px;
  border: 1px solid rgba(247, 241, 229, 0.16);
  pointer-events: none;
}

.page-head::after {
  content: '';
  position: absolute;
  right: -90px;
  bottom: -150px;
  width: 340px;
  height: 340px;
  border: 1px solid rgba(201, 168, 106, 0.22);
  border-radius: 50%;
  pointer-events: none;
}

.hero-copy {
  position: relative;
  z-index: 1;
  max-width: 720px;
}

.hero-copy h1 {
  margin: 0;
  font-family: 'Noto Serif SC', 'Source Han Serif SC', 'Songti SC', 'SimSun', Georgia, serif;
  font-size: clamp(2rem, 3.4vw, 2.85rem);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: 0.08em;
  color: #fbf6ea;
}

.hero-subtitle {
  margin: 10px 0 0;
  font-size: 14px;
  letter-spacing: 0.14em;
  color: #e4d8c4;
}

.hero-copy .sub {
  max-width: 62ch;
  margin: 10px 0 0;
  font-size: 13.5px;
  line-height: 1.85;
  color: rgba(247, 241, 229, 0.7);
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 20px;
}

.hero-btn {
  padding: 8px 16px;
  border: 1px solid rgba(247, 241, 229, 0.34);
  border-radius: 2px;
  background: transparent;
  color: #f7f1e5;
  font-size: 12.5px;
  letter-spacing: 0.08em;
  cursor: pointer;
  transition:
    color 0.18s ease,
    border-color 0.18s ease,
    background 0.18s ease;
}

.hero-btn:hover {
  border-color: #e8c9a0;
  color: #f0d9b5;
}

.hero-btn.primary {
  border-color: var(--dh-accent);
  background: var(--dh-accent);
  color: #fff;
}

.hero-btn.primary:hover {
  background: var(--dh-accent-soft);
  border-color: var(--dh-accent-soft);
  color: #fff;
}

.head-right {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  justify-content: space-between;
  gap: 14px;
  flex-shrink: 0;
}

.hero-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.hero-stat {
  min-width: 88px;
  padding: 10px 12px;
  border: 1px solid rgba(247, 241, 229, 0.18);
  background: rgba(255, 255, 255, 0.045);
}

.hero-stat strong {
  display: block;
  font-size: 22px;
  font-weight: 600;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  color: #f3e7d2;
}

.hero-stat span {
  display: block;
  margin-top: 2px;
  font-size: 10px;
  letter-spacing: 0.14em;
  color: rgba(247, 241, 229, 0.58);
}

.hero-stat.muted-stat strong {
  color: rgba(247, 241, 229, 0.55);
}

.page-head .admin-actions .btn {
  border-color: rgba(247, 241, 229, 0.28);
  background: rgba(255, 255, 255, 0.06);
  color: #f7f1e5;
}

.page-head .admin-actions .btn:hover {
  border-color: #e8c9a0;
  color: #f0d9b5;
}

/* hero 是深棕底：基础类的语义色是亮底取值，这里换亮色变体保证小字可读 */
.page-head .indexed-ok {
  color: #a9d3a1;
}

.page-head .unindexed {
  color: #f0c27b;
}

/* ---- 展厅导览 ---- */
.dh-tabs {
  gap: 0;
  margin: 0 0 var(--space-4);
  border-bottom: 1px solid var(--dh-line);
  overflow-x: auto;
}

.dh-tabs button {
  position: relative;
  display: flex;
  align-items: center;
  flex: 0 0 auto;
  padding: 12px 20px;
  border-bottom: 2px solid transparent;
  color: var(--dh-ink-soft);
  white-space: nowrap;
  transition: color 0.22s ease;
}

.dh-tabs button::after {
  content: '';
  position: absolute;
  left: 20px;
  right: 20px;
  bottom: -1px;
  height: 2px;
  background: var(--dh-accent);
  transform: scaleX(0);
  transform-origin: left;
  transition: transform 0.28s cubic-bezier(0.2, 0.7, 0.2, 1);
}

.dh-tabs button:hover::after {
  transform: scaleX(0.35);
}

.dh-tabs button span {
  font-size: 14px;
  letter-spacing: 0.08em;
}

.dh-tabs button.active {
  color: var(--dh-accent);
  border-bottom-color: transparent;
}

.dh-tabs button.active::after {
  transform: scaleX(1);
}

.dh-tabs button:hover {
  color: var(--dh-accent);
}

/* ---- 展柜与检索台 ---- */
.dh-panel {
  padding: 24px 26px;
  background: var(--dh-surface);
  border: 1px solid var(--dh-line);
  border-radius: 3px;
  box-shadow: 0 18px 40px -36px rgba(36, 31, 25, 0.5);
}

.dh-section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  padding-bottom: 14px;
  margin-bottom: 20px;
  border-bottom: 1px solid var(--dh-line);
}

/* 窄屏下说明不再挤在标题右侧换行成窄条，改为标题下方整行 */
@media (max-width: 640px) {
  .dh-section-head {
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
  }
}

.dh-section-head h2 {
  margin: 0;
  font-family: 'Noto Serif SC', 'Source Han Serif SC', 'Songti SC', 'SimSun', Georgia, serif;
  font-size: 1.55rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--dh-ink);
}

.dh-lead {
  max-width: 54ch;
  margin: 0;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--dh-ink-soft);
}

.dh-count {
  margin: 5px 0 0;
  font-size: 11.5px;
  letter-spacing: 0.08em;
  color: var(--dh-ink-soft);
}

.dh-search {
  padding: 14px 16px;
  margin-bottom: 20px;
  background: var(--dh-surface-2);
  border: 1px solid var(--dh-line);
  border-radius: 2px;
}

.dh-search .filters,
.dh-search .semantic {
  margin-bottom: 8px;
}

.dh-search .semantic {
  margin-bottom: 0;
}

.special-view input,
.special-view select,
.special-view textarea {
  background: var(--dh-field);
  border-color: var(--dh-line);
  color: var(--dh-ink);
  border-radius: var(--dh-radius);
}

.special-view .btn {
  border-radius: var(--dh-radius);
}

/* 页面里的辅助文字也跟随暖纸主题，而不是通用冷灰。 */
.special-view .muted,
.special-view .small {
  color: var(--dh-ink-soft);
}

.special-view .btn:not(.btn-secondary):not(.btn-danger):not(.ghost) {
  background: var(--dh-accent);
  border-color: var(--dh-accent);
}

.special-view .btn:not(.btn-secondary):not(.btn-danger):not(.ghost):hover {
  background: var(--dh-accent-soft);
  border-color: var(--dh-accent-soft);
}

/* Teleport 到 body 的弹窗不在 `.special-view` 内，按钮需要显式接回暖色主题。 */
.btn-dh-primary {
  border: 1px solid var(--dh-accent);
  background: var(--dh-accent);
  color: #fff;
}

.btn-dh-primary:hover:not(:disabled) {
  border-color: var(--dh-accent-soft);
  background: var(--dh-accent-soft);
}

.special-view .btn-secondary {
  border-color: var(--dh-line);
  color: var(--dh-ink-soft);
}

.special-view .btn.ghost {
  border-color: var(--dh-line);
  color: var(--dh-accent);
  background: transparent;
}

.special-view .btn.ghost:hover {
  border-color: var(--dh-accent);
  background: var(--dh-surface-2);
}

/* ---- 展签卡片 ---- */
.item-grid {
  gap: 18px;
}

.special-view .dh-card {
  position: relative;
  /* 纵向弹性布局：footer（分隔线 + 关系数 + 查看档案）钉在卡片底部，
     同行卡片内容高矮不一时底部仍对齐 */
  display: flex;
  flex-direction: column;
  padding: 18px 18px 14px;
  background: var(--dh-surface);
  border: 1px solid var(--dh-line);
  border-top: 3px solid var(--card-accent, var(--dh-accent));
  border-radius: 2px;
  box-shadow: none;
  transition:
    transform 0.18s ease,
    border-color 0.18s ease,
    box-shadow 0.18s ease;
}

.special-view .dh-card:hover {
  transform: translateY(-3px);
  border-color: var(--dh-gold);
  box-shadow: 0 18px 34px -28px rgba(36, 31, 25, 0.55);
}

.dh-card-top {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-bottom: 10px;
}

.dh-card .scv-badge {
  border-radius: 2px;
  letter-spacing: 0.06em;
}

.special-view .dh-card h3 {
  display: -webkit-box;
  overflow: hidden;
  /* 题名区固定两行高：一行题名的卡片也占两行，下方各行（责任者/简介/标签）
     在同排卡片间对齐，而不是被两行题名的卡片整体压低 */
  min-height: 3.1em;
  margin: 6px 0 8px;
  font-family: 'Noto Serif SC', 'Source Han Serif SC', 'Songti SC', 'SimSun', Georgia, serif;
  font-size: 1.1rem;
  font-weight: 600;
  line-height: 1.55;
  letter-spacing: 0.03em;
  color: var(--dh-ink);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.special-view .dh-card .meta,
.special-view .dh-card .desc {
  color: var(--dh-ink-soft);
}

/* 题名下的责任者/年代/载体一行放不下时省略，而不是把卡片撑高 */
.special-view .dh-card .meta {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 简介固定三行高、最多三行：line-clamp 自带省略号，定高让不足三行的简介
   也与标签行对齐 */
.special-view .dh-card .desc {
  display: -webkit-box;
  overflow: hidden;
  min-height: calc(var(--text-sm) * 1.6 * 3);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

/* 机构/关键词行与底部分隔线保底间距：内容顶满卡片高度时 chip 不再贴着横线 */
.special-view .dh-card .orgs {
  margin: 0 0 6px;
}

.dh-card .hl {
  background: var(--dh-surface-2);
  color: var(--dh-ink-soft);
  border-radius: 2px;
}

.dh-card .hl b {
  color: var(--dh-accent);
}

.dh-card .org-chip {
  border-color: var(--dh-line);
  color: var(--dh-ink-soft);
  border-radius: 2px;
}

.dh-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--dh-line);
}

/* 钉底（特异性压过上面的通用 footer 规则）：分隔线与操作行在同行卡片间对齐 */
.special-view .dh-card footer {
  margin-top: auto;
}

.card-tags {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}

.card-open {
  color: var(--dh-ink-soft);
  font-size: 11.5px;
  letter-spacing: 0.04em;
  transition:
    color 0.18s ease,
    transform 0.18s ease;
}

.special-view .dh-card:hover .card-open {
  color: var(--dh-accent);
  transform: translateX(2px);
}

.special-view .dh-card:focus-visible {
  outline: 2px solid var(--dh-accent);
  outline-offset: 3px;
}

.item-card.skeleton {
  pointer-events: none;
}

.sk {
  display: block;
  border-radius: 2px;
  background: linear-gradient(90deg, var(--dh-surface-2) 25%, var(--dh-paper) 37%, var(--dh-surface-2) 63%);
  background-size: 400% 100%;
  animation: sk-shimmer 1.4s ease infinite;
}

.sk-badge {
  width: 58px;
  height: 18px;
  margin-left: auto;
}

.sk-title {
  width: 82%;
  height: 20px;
  margin: 14px 0 10px;
}

.sk-line {
  width: 100%;
  height: 12px;
  margin-bottom: 8px;
}

.sk-line.short {
  width: 62%;
}

@keyframes sk-shimmer {
  from {
    background-position: 100% 0;
  }

  to {
    background-position: 0 0;
  }
}

.dh-card .tag {
  border-color: var(--dh-line);
  color: var(--dh-ink-soft);
  border-radius: 2px;
}

.dh-card .tag.warn {
  color: var(--color-warning-text);
  border-color: #d59a3a;
}

/* ---- 语义检索结果 ---- */
.special-view .semantic-hits {
  background: var(--dh-surface-2);
  border-color: var(--dh-line);
  border-radius: 2px;
}

.special-view .hit {
  border-bottom-color: var(--dh-line);
}

/* ---- 图谱与策展面板 ---- */
.special-view .entry,
.special-view .graph-focus {
  background: var(--dh-surface-2);
  border-color: var(--dh-line);
  border-radius: 2px;
}

.special-view .entry-chip {
  background: var(--dh-paper);
  border-color: var(--dh-line);
  color: var(--dh-ink-soft);
  border-radius: 2px;
}

.special-view .entry-chip:hover {
  border-color: var(--dh-gold);
  color: var(--dh-accent);
}

.special-view .entry-chip.active {
  background: var(--dh-accent);
  border-color: var(--dh-accent);
  color: #fff;
}

.special-view .focus-kind,
.special-view .focus-chip {
  background: var(--dh-paper);
  color: var(--dh-ink-soft);
  border-radius: 2px;
}

.special-view .focus-label {
  color: var(--dh-ink-soft);
}

.special-view .curation-form label,
.special-view .resource-form label {
  color: var(--dh-ink-soft);
}

.special-view .manage-list,
.special-view .manage-row {
  border-color: var(--dh-line);
}

.special-view .page-size,
.special-view .page-input {
  background: var(--dh-field);
  border-color: var(--dh-line);
  color: var(--dh-ink);
  border-radius: 2px;
}

/* ---- 统一圆角与控件尺度 ----
   展厅沿用暖纸与朱砂色，但面板、卡片与表单控件使用同一档圆角；
   混用 2/3/4px 会让相邻区块看起来不属于同一套界面。 */
.page-head,
.dh-panel,
.dh-search,
.special-view .dh-card,
.special-view .entry,
.special-view .graph-focus,
.special-view .semantic-hits,
.special-view .entry-chip,
.special-view .focus-kind,
.special-view .focus-chip,
.special-view input,
.special-view select,
.special-view textarea,
.special-view .btn,
.hero-btn {
  border-radius: var(--dh-radius);
}

/* ---- 展厅动效 ----
   原则：入场短、位移小、只做一次；悬停只抬 3px。展览的节奏感来自错峰，
   不是来自大幅运动。所有动画在 prefers-reduced-motion 下关闭。 */
@keyframes dh-rise {
  from {
    opacity: 0;
    transform: translateY(14px);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes dh-fade {
  from {
    opacity: 0;
  }

  to {
    opacity: 1;
  }
}

@keyframes dh-breathe {
  from {
    opacity: 0.7;
    transform: translate(0, 0) scale(1);
  }

  to {
    opacity: 1;
    transform: translate(-10px, -8px) scale(1.08);
  }
}

.hero-copy > * {
  animation: dh-rise 0.55s cubic-bezier(0.2, 0.7, 0.2, 1) backwards;
}

.hero-copy > :nth-child(1) {
  animation-delay: 0.04s;
}

.hero-copy > :nth-child(2) {
  animation-delay: 0.1s;
}

.hero-copy > :nth-child(3) {
  animation-delay: 0.16s;
}

.hero-copy > :nth-child(4) {
  animation-delay: 0.22s;
}

.head-right {
  animation: dh-fade 0.65s 0.32s backwards;
}

.page-head::after {
  animation: dh-breathe 18s ease-in-out infinite alternate;
}

.dh-tabs {
  animation: dh-fade 0.45s 0.08s backwards;
}

.dh-panel {
  animation: dh-rise 0.42s cubic-bezier(0.2, 0.7, 0.2, 1) backwards;
}

.dh-section-head {
  animation: dh-fade 0.4s 0.04s backwards;
}

.dh-search {
  animation: dh-rise 0.45s 0.08s backwards;
}

.special-view .dh-card {
  animation: dh-rise 0.45s cubic-bezier(0.2, 0.7, 0.2, 1) backwards;
  animation-delay: var(--card-delay, 0ms);
}

.special-view .semantic-hits {
  animation: dh-rise 0.4s cubic-bezier(0.2, 0.7, 0.2, 1) backwards;
}

.special-view .btn,
.special-view .entry-chip,
.hero-btn {
  transition:
    transform 0.12s ease,
    background 0.18s ease,
    border-color 0.18s ease,
    color 0.18s ease;
}

.special-view .btn:active,
.special-view .entry-chip:active,
.hero-btn:active {
  transform: translateY(1px);
}

@media (prefers-reduced-motion: reduce) {
  .special-view,
  .special-view *,
  .special-view *::before,
  .special-view *::after {
    animation-duration: 0.001ms !important;
    animation-delay: 0ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
    scroll-behavior: auto !important;
  }
}

@media (max-width: 640px) {
  /* 390px 管理端有四个页签，20px 的左右内边距会让最后一个被裁掉。 */
  .dh-tabs button {
    padding: 11px 12px;
  }

  .dh-tabs button::after {
    left: 12px;
    right: 12px;
  }
}

@media (max-width: 900px) {
  .special-view {
    padding: 14px 12px 24px;
  }

  .page-head {
    flex-direction: column;
    padding: 26px 24px;
  }

  .head-right {
    align-items: flex-start;
  }

  .dh-section-head {
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }

  .dh-panel {
    padding: 18px 16px;
  }
}
</style>
