/** 特藏展厅的数据与操作：分类字典、列表筛选分页、语义检索、详情抽展、 */
import { computed, nextTick, ref } from 'vue'
import * as api from '../../api/specialCollection'
import { extractErrorMessage } from '../../api/client'
import { useAsyncGuard } from '../useAsyncGuard'
import { useBackgroundTask } from '../useBackgroundTask'
import { scrollBehavior } from '../../utils/motion'
import { TYPE_COLORS as GRAPH_TYPE_COLORS, colorOf as graphColorOf } from '../../utils/graphModel'
import { COLLECTION_TYPE_COLORS } from '../../utils/chartTheme'

// 类型 -> 颜色
const TYPE_COLORS = { ...COLLECTION_TYPE_COLORS, ...GRAPH_TYPE_COLORS }

/** color信息 */
function colorOf(kind) {
  return TYPE_COLORS[kind] || graphColorOf(kind)
}

/**
 * 空ResourceForm信息
 *
 * @returns 处理结果
 */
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

/** 列表卡片只展示标签型关键词；开放数据导入的 dict 形状交给详情页 */
function keywordsOf(item) {
  if (!Array.isArray(item.keywords)) return []
  return item.keywords.filter((word) => typeof word === 'string' && word.trim())
}

/** paper统计信息 */
function paperCountOf(item) {
  const matched = /共\s*(\d+)\s*篇/.exec(item.description || '')
  return matched ? Number(matched[1]) : null
}

/** yearRange信息 */
function yearRangeOf(item) {
  const matched = /发表年份\s*([\d–\-—~]+)/.exec(item.description || '')
  return matched ? matched[1] : ''
}

/** orgs信息 */
function orgsOf(item) {
  const matched = /主要单位[：:]\s*([^；]+)/.exec(item.description || '')
  if (!matched) return []
  return matched[1]
    .split(/[、,，]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

/** 向量库里的正文以 `[题名]` 开头，结果列表不再重复题名 */
function snippetOf(hit) {
  const text = String(hit?.snippet || '').trim()
  const title = String(hit?.title || '').trim()
  return title && text.startsWith(`[${title}]`) ? text.slice(title.length + 2).trim() : text
}

/** 展厅数据与方法 */
export function useSpecialItems({
  auth,
  tab,
  router,
  run,
  error,
  notice,
  askConfirm,
  syncItemQuery,
  refreshStats,
}) {
  const types = ref([])
  const items = ref([])
  const total = ref(0)
  const page = ref(1)
  const size = ref(12)
  const keyword = ref('')
  const itemsTypeFilter = ref('')
  // 管理端归档筛选；公开展柜始终只请求 active，不受这里影响
  const itemsStatusFilter = ref('active')

  const semanticQuery = ref('')
  const semanticHits = ref([])
  const semanticEmpty = ref(false)
  const itemsSection = ref(null)

  const editingItemId = ref(null)
  const savingItem = ref(false)
  const extractingItemId = ref(null)
  const resourceForm = ref(emptyResourceForm())
  const resourceDialogOpen = ref(false)
  const resourceError = ref('')
  const selectedIds = ref([])
  const batchBusy = ref(false)

  // 详情抽展：列表卡片不提供详情入口，由这里承载，避免卡片点击与勾选冲突
  const detailItemId = ref(null)

  const { loading: itemsLoading, error: itemsError, run: runItems } = useAsyncGuard('操作失败')
  const extractTask = useBackgroundTask()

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

  // 抽展可以在当前页内前后翻阅：列表顺序就是读者的浏览顺序
  const detailIndex = computed(() =>
    items.value.findIndex((item) => Number(item.id) === Number(detailItemId.value)),
  )
  const detailPrev = computed(() => (detailIndex.value > 0 ? items.value[detailIndex.value - 1] : null))
  const detailNext = computed(() =>
    detailIndex.value >= 0 && detailIndex.value < items.value.length - 1
      ? items.value[detailIndex.value + 1]
      : null,
  )

  const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))

  /** 加载Types信息 */
  async function loadTypes() {
    const data = await run(() => api.listTypes())
    if (Array.isArray(data)) types.value = data
  }

  /** 列表会被翻页与改筛选连续重发，慢响应不能把新页覆盖回旧页 */
  async function loadItems() {
    // 翻页、筛选或刷新后勾选状态不再对应同一批行；不要静默保留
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
      // 删除末页最后一条后页码会越界；夹到最后一页再取一次
      const pages = Math.max(1, Math.ceil(total.value / size.value))
      if (page.value > pages) {
        page.value = pages
        return loadItems()
      }
      items.value = data.items || []
    }
  }

  /** 改筛选条件前先回到第 1 页，避免筛选后页数减少导致页码越界 */
  async function applyFilters() {
    page.value = 1
    await loadItems()
    scrollToItems()
  }

  /** 重置Filters信息 */
  async function resetFilters() {
    keyword.value = ''
    itemsTypeFilter.value = ''
    itemsStatusFilter.value = 'active'
    page.value = 1
    await loadItems()
    scrollToItems()
  }

  /** 列表可达数百页，必须支持直接跳页 */
  async function jumpToPage(value) {
    const target = Number(value)
    if (!Number.isFinite(target) || target <= 0) return
    page.value = Math.min(Math.round(target), totalPages.value)
    await loadItems()
    scrollToItems()
  }

  /** changeSize信息 */
  async function changeSize(value) {
    size.value = Number(value)
    page.value = 1
    await loadItems()
    scrollToItems()
  }

  /** 翻页后回到展柜顶部：否则读者停在页脚，看到的是新一页的末尾 */
  async function scrollToItems() {
    await nextTick()
    // 「特藏展厅」与「档案管理」复用同一套分页；管理区没有 itemsSection ref， 用当前可见的 panel 兜底，翻页后同样回到列表顶部
    const target = itemsSection.value || document.querySelector('.special-view .panel.dh-panel')
    target?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
  }

  /** 启动创建Resource信息 */
  function startCreateResource() {
    editingItemId.value = null
    resourceForm.value = emptyResourceForm()
    resourceError.value = ''
    resourceDialogOpen.value = true
  }

  /**
   * 启动EditResource信息
   *
   * @param item 参数值
   */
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

  /** 关闭ResourceDialog信息 */
  function closeResourceDialog() {
    if (savingItem.value) return
    resourceDialogOpen.value = false
    resourceError.value = ''
  }

  /**
   * 保存Resource信息
   */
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
      await refreshStats()
    } catch (e) {
      resourceError.value = extractErrorMessage(e, '保存资料失败')
    } finally {
      savingItem.value = false
    }
  }

  /** 切换选择信息 */
  function toggleSelect(id) {
    const index = selectedIds.value.indexOf(id)
    if (index >= 0) selectedIds.value.splice(index, 1)
    else selectedIds.value.push(id)
  }

  /** 切换选择信息 */
  function toggleSelectAll() {
    selectedIds.value = pageAllSelected.value ? [] : items.value.map((item) => item.id)
  }

  /** 清空Selection信息 */
  function clearSelection() {
    selectedIds.value = []
  }

  /**
   * 运行Batch信息
   *
   * @param itemsToRun 参数值
   * @param action 参数值
   *
   * @returns 处理结果
   */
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

  /**
   * doBatch状态
   *
   * @param status 参数值
   */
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
      await refreshStats()
      notice.value = `${status === 'archived' ? '归档' : '恢复'}完成：成功 ${ok} 条${fail ? `，失败 ${fail} 条` : ''}。`
      if (fail) error.value = '部分资料更新状态失败，请重试或检查数据。'
    } finally {
      batchBusy.value = false
    }
  }

  /**
   * doBatch删除信息
   */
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
      await refreshStats()
      notice.value = `删除完成：成功 ${ok} 条${fail ? `，失败 ${fail} 条` : ''}。`
      if (fail) error.value = '部分资料删除失败，请重试或检查数据。'
    } finally {
      batchBusy.value = false
    }
  }

  /** 确认BatchArchive信息 */
  function confirmBatchArchive() {
    const count = selectedActiveCount.value
    if (!count) return
    askConfirm(
      '批量归档',
      `确定归档所选 ${count} 条正常资料？归档后不参与公开检索、图谱与策展，正文、关系与向量保留，可随时恢复。`,
      () => doBatchStatus('archived'),
    )
  }

  /** 确认BatchRestore信息 */
  function confirmBatchRestore() {
    const count = selectedArchivedCount.value
    if (!count) return
    askConfirm('批量恢复', `确定恢复所选 ${count} 条归档资料？恢复后会重新出现在公开检索与图谱中。`, () =>
      doBatchStatus('completed'),
    )
  }

  /** 确认Batch删除信息 */
  function confirmBatchDelete() {
    const count = selectedItems.value.length
    if (!count) return
    askConfirm(
      '批量删除',
      `确定永久删除所选 ${count} 条资料？其语义索引与关系数据会一并删除，不可恢复。`,
      doBatchDelete,
    )
  }

  /**
   * 提取Resource信息
   *
   * @param item 参数值
   */
  async function extractResource(item) {
    extractingItemId.value = item.id
    error.value = ''
    try {
      await extractTask.start(() => api.extractItem(item.id), {
        onDone: async (result) => {
          notice.value = `「${item.title}」已生成 ${result?.triples ?? 0} 条关系`
          await loadItems()
          await refreshStats()
        },
        onError: (e) => {
          error.value = extractErrorMessage(e, '关系重建失败')
        },
      })
    } finally {
      extractingItemId.value = null
    }
  }

  /** 移除Resource信息 */
  async function removeResource(item) {
    askConfirm('删除资料', `确定删除「${item.title}」？该资料的语义索引与关系数据将一并删除`, () =>
      doRemoveResource(item),
    )
  }

  /** do移除Resource信息 */
  async function doRemoveResource(item) {
    error.value = ''
    try {
      await api.deleteItem(item.id)
      notice.value = '资料及其关联数据已删除。'
      await loadItems()
      await refreshStats()
    } catch (e) {
      error.value = extractErrorMessage(e, '删除资料失败')
    }
  }

  /** viewResource信息 */
  function viewResource(item) {
    detailItemId.value = item.id
  }

  /** archiveResource信息 */
  function archiveResource(item) {
    askConfirm(
      '归档资料',
      `确定归档「${item.title}」？归档后不会出现在公开检索、图谱与策展中，正文、关系和向量会保留，可随时恢复。`,
      () => doSetItemStatus(item, 'archived'),
    )
  }

  /** restoreResource信息 */
  function restoreResource(item) {
    askConfirm('恢复资料', `确定恢复「${item.title}」？恢复后会重新出现在公开检索与图谱中。`, () =>
      doSetItemStatus(item, 'completed'),
    )
  }

  /**
   * do设置条目状态
   *
   * @param item 参数值
   * @param status 参数值
   */
  async function doSetItemStatus(item, status) {
    error.value = ''
    notice.value = ''
    try {
      await api.updateItemStatus(item.id, status)
      notice.value = status === 'archived' ? '资料已归档。' : '资料已恢复。'
      await loadItems()
      await refreshStats()
    } catch (e) {
      error.value = extractErrorMessage(e, '更新资料状态失败')
    }
  }

  /** 运行Semantic信息 */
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

  /** 清空Semantic信息 */
  function clearSemantic() {
    semanticQuery.value = ''
    semanticHits.value = []
    semanticEmpty.value = false
  }

  /** 打开条目详情 */
  function openDetail(item) {
    if (!item?.id) return
    if (item.is_scholar) {
      router.push({ name: 'scholar-profile', params: { id: item.id } })
      return
    }
    detailItemId.value = Number(item.id)
    syncItemQuery(item.id, { push: true })
  }

  /** 语义检索结果只有 id 与摘要；先取一次详情才能判断是否该进学人档案页 */
  async function openSemanticHit(hit) {
    const id = Number(hit?.item_id)
    if (!Number.isFinite(id) || id <= 0) return
    const detail = await run(() => api.getItem(id), {
      latest: true,
      latestKey: 'semantic-open',
    })
    if (detail) openDetail(detail)
  }

  /** 抽展内前后翻阅：替换当前历史项，不把每一篇都塞进浏览记录 */
  function navigateDetail(item) {
    if (!item?.id) return
    if (item.is_scholar) {
      router.push({ name: 'scholar-profile', params: { id: item.id } })
      return
    }
    detailItemId.value = Number(item.id)
    syncItemQuery(item.id)
  }

  /** 关闭Detail信息 */
  function closeDetail() {
    detailItemId.value = null
    syncItemQuery(null)
  }

  /** 从详情抽展进入学人档案页：先关抽展再跳，离开本页时抽展自然卸载 */
  function openScholarProfile(item) {
    if (!item?.id) return
    detailItemId.value = null
    router.push({ name: 'scholar-profile', params: { id: item.id } })
  }

  return {
    types,
    items,
    total,
    page,
    size,
    keyword,
    itemsTypeFilter,
    itemsStatusFilter,
    semanticQuery,
    semanticHits,
    semanticEmpty,
    itemsSection,
    itemsLoading,
    itemsError,
    editingItemId,
    savingItem,
    extractingItemId,
    resourceForm,
    resourceDialogOpen,
    resourceError,
    selectedIds,
    batchBusy,
    detailItemId,
    detailPrev,
    detailNext,
    pageAllSelected,
    someSelected,
    selectedActiveCount,
    selectedArchivedCount,
    colorOf,
    keywordsOf,
    paperCountOf,
    yearRangeOf,
    orgsOf,
    snippetOf,
    loadTypes,
    loadItems,
    applyFilters,
    resetFilters,
    jumpToPage,
    changeSize,
    startCreateResource,
    startEditResource,
    closeResourceDialog,
    saveResource,
    toggleSelect,
    toggleSelectAll,
    clearSelection,
    confirmBatchArchive,
    confirmBatchRestore,
    confirmBatchDelete,
    extractResource,
    removeResource,
    viewResource,
    archiveResource,
    restoreResource,
    runSemantic,
    clearSemantic,
    openDetail,
    openSemanticHit,
    navigateDetail,
    closeDetail,
    openScholarProfile,
  }
}
