/**
 * 特藏知识图谱：子图加载、实体/关键词聚焦、候选建议、统计、关系重建与语义索引。
 */
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import * as api from '../../api/specialCollection'
import { extractErrorMessage } from '../../api/client'
import { useBackgroundTask } from '../useBackgroundTask'

const NODE_KINDS = new Set(['person', 'org', 'place', 'work', 'event', 'time', 'keyword', 'concept'])

/** 只去掉已知的节点类型前缀；论文题名/期刊名里的冒号必须保留。 */
function nodeName(value) {
  const text = String(value || '')
  const separator = text.indexOf(':')
  if (separator < 0) return text
  return NODE_KINDS.has(text.slice(0, separator)) ? text.slice(separator + 1) : text
}

/**
 * 图谱状态与方法。
 *
 * `syncGraphScope` 把聚焦写回 URL；`refreshItems` 用于语义索引建立后刷新展厅列表。
 */
export function useSpecialGraph({ run, error, notice, askConfirm, syncGraphScope, refreshItems }) {
  const graph = ref({ nodes: [], edges: [], triple_count: 0 })
  const graphStats = ref(null)
  const graphLoading = ref(false)
  const graphTypeFilter = ref('')

  // 建立索引可能跑很久（全量约 25 分钟），要给出进行中的反馈
  const reindexing = ref(false)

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
  const rebuildTask = useBackgroundTask()
  const reindexTask = useBackgroundTask()

  /** 未索引的条目数 —— 决定要不要提醒管理员去建立索引。 */
  const unindexedCount = computed(() => {
    // null 表示索引状态尚未读取；不能当成 0，否则按钮会在状态未知时触发强制全量重建。
    if (!graphStats.value) return null
    return Math.max((graphStats.value.items || 0) - (graphStats.value.indexed || 0), 0)
  })

  onBeforeUnmount(() => {
    clearTimeout(suggestionTimer)
    suggestionsCleared()
  })

  async function loadGraph() {
    graphLoading.value = true
    const params = { limit: edgeLimit.value }
    if (graphTypeFilter.value) params.collection_type = graphTypeFilter.value
    if (predicateFilter.value) params.predicate = predicateFilter.value
    if (keywordFilter.value.trim()) params.keyword = keywordFilter.value.trim()
    else if (subjectFilter.value.trim()) params.subject = subjectFilter.value.trim()
    // 防过期由 useAsyncGuard 的 latest 语义承担：被更新的调用取代的请求
    // 在完成时返回 undefined，`if (data)` 就是过期判断，不再自建第二道序号。
    const data = await run(() => api.getGraph(params), { latest: true, latestKey: 'graph' })
    if (data) {
      graph.value = data
      graphFocus.value = data.focus || null
      // 后端会把与实体同名的关键词改按实体返回；筛选状态与 URL 必须一起切换，
      // 否则输入框仍显示关键词、刷新后又走回旧路径。
      if (data.focus?.type === 'entity' && keywordFilter.value) {
        const resolved = String(data.focus.resolved || keywordFilter.value).trim()
        subjectFilter.value = resolved
        keywordFilter.value = ''
        syncGraphScope({ subject: resolved })
      }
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

  /** 从别处跳进图谱看某个实体时，先清掉关系/类别筛选，展示它的全部关系。 */
  function clearGraphScopeFilters() {
    predicateFilter.value = ''
    graphTypeFilter.value = ''
  }

  /**
   * 建立语义索引。
   *
   * 开放数据导入只写 SQLite 行，索引必须显式触发；新条目因此可能暂时无法参与语义检索。
   */
  function reindexAll() {
    // 全部已索引时是一次活跃资料重建；归档向量保持原样，仍可能需要较长嵌入时间。
    if (unindexedCount.value === 0) {
      askConfirm(
        '重建语义索引',
        '全部活跃资料都已建立索引。重建会逐条重新计算活跃条目的嵌入，耗时较长并占用嵌入服务，继续？',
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
      await reindexTask.start(() => api.reindexSpecial({ force }), {
        onDone: async (result) => {
          const done = result?.indexed ?? 0
          const failed = result?.errors ?? 0
          notice.value = `已建立语义索引 ${done} 条` + (failed ? `，失败 ${failed} 条（可重试）` : '') + '。'
          await refreshItems()
          await loadGraphStats()
        },
        onError: (e) => {
          error.value = extractErrorMessage(e, '建立索引失败')
        },
      })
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
    await rebuildTask.start(() => api.rebuildGraph(graphTypeFilter.value), {
      onDone: async (result) => {
        const extracted = result?.extracted ?? 0
        const failed = Array.isArray(result?.failed) ? result.failed.length : Number(result?.failed ?? 0)
        notice.value = `关系重建完成：成功 ${extracted} 条${failed ? `，失败 ${failed} 条` : ''}。`
        await loadGraph()
        await loadGraphStats()
      },
      onError: (e) => {
        error.value = extractErrorMessage(e, '关系重建失败')
      },
    })
  }

  return {
    graph,
    graphStats,
    graphLoading,
    graphTypeFilter,
    reindexing,
    focusNodeId,
    predicateFilter,
    subjectFilter,
    keywordFilter,
    edgeLimit,
    predicateOptions,
    keywordOptions,
    graphFocus,
    entitySuggestions,
    unindexedCount,
    nodeName,
    loadGraph,
    focusSubject,
    focusKeyword,
    onKeywordInput,
    onSubjectInput,
    clearSubject,
    suggestionsCleared,
    suggestEntities,
    loadGraphStats,
    clearGraphScopeFilters,
    reindexAll,
    doReindex,
    rebuildAll,
    doRebuildAll,
    rebuildRunning: rebuildTask.running,
    reindexRunning: reindexTask.running,
    // TaskStatus 展示用：复用 useBackgroundTask 已轮询到的耗时与状态标签，
    // 不在视图里另起一份计时。
    reindexElapsed: reindexTask.elapsed,
    reindexStatusLabel: reindexTask.statusLabel,
  }
}
