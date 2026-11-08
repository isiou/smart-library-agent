/**
 * 图谱的数据整形：取子图、算邻域、决定标签可见性。
 *
 * 为什么这里只有数据逻辑，没有布局
 *
 * 布局与渲染交给 AntV G6（`GraphCanvas.vue` + `graphLayout.js`）。这个模块只保留
 * 纯数据变换 —— 它们是本项目自己的业务规则（默认展示多少个节点、聚焦时看谁的邻域、
 * 哪些节点配得上标签），与用哪个渲染库无关，所以既值得测、也应该被测。
 *
 * 回归绊线：这里曾有整套手写的力导向布局，换库后它就是死代码 —— 留着会比删掉更糟：
 * 验证脚本会继续跑它并且全绿，看起来像覆盖了图谱逻辑，实际测的是一段没人调用的代码。
 * 所以布局与渲染代码不得回到本模块。
 */
// 守卫脚本用 Node 原生 ESM 直接导入本文件，不会像 Vite 那样补全后缀；
// 这里必须写全 .js，否则 verify_graph_model.mjs 会 ERR_MODULE_NOT_FOUND。
import { GRAPH_TYPE_COLORS } from './chartTheme.js'

/** 一次参与渲染的节点数上限。 */
export const BUDGET_CHOICES = [30, 60, 100, 150]
export const DEFAULT_BUDGET = 30

/** 节点类型色统一登记在 chartTheme.js，这里保留兼容导出供画布与视图取用。 */
export const TYPE_COLORS = GRAPH_TYPE_COLORS

export const TYPE_LABELS = {
  person: '人物',
  place: '地点',
  org: '机构',
  work: '著作',
  event: '事件',
  time: '时间',
  keyword: '关键词',
  concept: '概念',
}

/** 节点 id 形如 `person:林鹏`。 */
export function kindOf(id) {
  return String(id).split(':')[0] || 'concept'
}

/** 节点 id 的显示名：去掉类型前缀后的剩余部分，冒号可以出现多次。 */
export function labelOf(id) {
  return String(id).split(':').slice(1).join(':') || String(id)
}

/**
 * 点击节点应该请求什么。
 *
 * 关键约束：不能只在当前已加载的子图里做 1 跳过滤。从「厦门大学嘉庚学院」
 * 的图里点击「陈嘉庚」，当前子图里只有两者之间的那一条边；用户想看的是
 * 陈嘉庚在全部资料里的关系。所以点击一律回到后端重新查询。
 * 返回 `{type:'keyword'}` 或 `{type:'entity'}`，由页面决定调用哪个入口。
 */
export function focusActionForNode(nodeId) {
  const kind = kindOf(nodeId)
  return {
    type: kind === 'keyword' ? 'keyword' : 'entity',
    name: labelOf(nodeId),
  }
}

/** 类型对应的颜色；未知类型统一用 concept 的颜色，避免画布出现透明节点。 */
export function colorOf(kind) {
  return TYPE_COLORS[kind] || TYPE_COLORS.concept
}

/** 长标签在画布上要截断 —— 一条 40 字的机构名会压住整个图。 */
export function shortLabel(text, max = 14) {
  const value = String(text || '')
  return value.length > max ? `${value.slice(0, max)}…` : value
}

/**
 * 选中节点的关系列表，保留方向。
 *
 * `outbound` 表示选中节点是主语。只给谓词与另一端时，「厦门市 位于 福建省」
 * 与「海沧区 位于 厦门市」会读成同一句话，入边会被误读成出边。
 */
export function relationsForNode(edges, nodeId) {
  if (!nodeId) return []
  return edges
    .filter((edge) => edge.source === nodeId || edge.target === nodeId)
    .map((edge) => {
      const outbound = edge.source === nodeId
      const otherId = outbound ? edge.target : edge.source
      return {
        ...edge,
        outbound,
        otherId,
        otherLabel: labelOf(otherId),
        fullLabel: `${labelOf(edge.source)} ${edge.label || '关联'} ${labelOf(edge.target)}`,
      }
    })
}

/**
 * 画布上是否给每条边显示关系名。
 *
 * 聚焦视图与 12 个节点以内的小图，边上的关系名才是读者要的信息；
 * 大图几十上百条边全部标注会糊成一片，只在悬停/选中时显示。
 */
export function showEdgeLabels(edgeCount, { focusMode = false } = {}) {
  const limit = focusMode ? 36 : 24
  return Number(edgeCount) > 0 && Number(edgeCount) <= limit
}

/** 每个节点出现的次数（作为边的任一端都算）。 */
export function buildDegrees(edges) {
  const degrees = {}
  for (const edge of edges) {
    degrees[edge.source] = (degrees[edge.source] || 0) + 1
    degrees[edge.target] = (degrees[edge.target] || 0) + 1
  }
  return degrees
}

/**
 * 取当前要展示的子图。
 *
 * - 有聚焦：只取该节点 + 一跳邻居（无论原图多大，自我网络都读得懂）
 * - 无聚焦：按度数降序取前 `budget` 个 —— 高度数节点是骨架，
 *   先看懂它们比把几百个节点一次糊上去有用得多
 *
 * 只保留两端都在子图内的边，否则会渲染出通向看不见节点的悬空连线。
 */
export function selectSubgraph(nodes, edges, options = {}) {
  const budget = options.budget ?? DEFAULT_BUDGET
  const focusedId = options.focusedId || ''
  const pinId = options.pinId || ''
  const degrees = buildDegrees(edges)
  const degreeOf = (id) => degrees[id] || 0
  const ordered = [...nodes].sort(
    (a, b) => degreeOf(b.id) - degreeOf(a.id) || String(a.id).localeCompare(String(b.id)),
  )

  let visible
  if (focusedId) {
    const keep = new Set([focusedId])
    for (const edge of edges) {
      if (edge.source === focusedId) keep.add(edge.target)
      if (edge.target === focusedId) keep.add(edge.source)
    }
    // 聚焦也要遵守预算：度数极高的年份/机构实体可能有数百个邻居，
    // 全部塞进同心圆会重叠成实心圆盘；保留焦点与关键词锚点，再按关联度补足。
    const candidates = ordered.filter((node) => keep.has(node.id))
    const required = new Set([focusedId, pinId].filter(Boolean))
    const requiredNodes = candidates.filter((node) => required.has(node.id))
    const rest = candidates
      .filter((node) => !required.has(node.id))
      .slice(0, Math.max(0, budget - requiredNodes.length))
    visible = [...requiredNodes, ...rest]
  } else if (nodes.length <= budget) {
    visible = nodes
  } else {
    // 关键词节点通常度数只有 1，按度数排序会被预算挤掉；它是当前视图的锚点，
    // 必须像聚焦节点一样拥有保留席位。
    const pinned = pinId && nodes.some((node) => node.id === pinId)
    const rest = ordered.filter((node) => node.id !== pinId)
    visible = pinned
      ? [...ordered.filter((node) => node.id === pinId), ...rest.slice(0, budget - 1)]
      : ordered.slice(0, budget)
  }

  /**
   * 预算先按节点度数取，再删两端不都在子图里的边。这个顺序会留下孤点：
   * 年份「2020」度数很高（连着一批论文），但论文被预算挤掉后，它就没有任何可见边，
   * 于是在画布边缘孤零零地悬着。先删孤点，再用仍然相连的候选补足预算。
   */
  if (!focusedId) {
    const selected = new Set(visible.map((node) => node.id))
    const connected = new Set()
    for (const edge of edges) {
      if (selected.has(edge.source) && selected.has(edge.target)) {
        connected.add(edge.source)
        connected.add(edge.target)
      }
    }
    visible = visible.filter((node) => connected.has(node.id) || node.id === pinId)

    const kept = new Set(visible.map((node) => node.id))
    if (visible.length < budget) {
      for (const node of ordered) {
        if (visible.length >= budget) break
        if (kept.has(node.id)) continue
        const connects = edges.some(
          (edge) =>
            (edge.source === node.id && kept.has(edge.target)) ||
            (edge.target === node.id && kept.has(edge.source)),
        )
        if (connects) {
          visible.push(node)
          kept.add(node.id)
        }
      }
    }
  }

  const keep = new Set(visible.map((node) => node.id))
  const visibleEdges = edges.filter((edge) => keep.has(edge.source) && keep.has(edge.target))

  return {
    nodes: visible,
    edges: visibleEdges,
    degrees,
    truncated: nodes.length > visible.length,
    /** 聚焦目标根本不在数据里 —— 界面要如实说明，而不是给一片空白。 */
    focusMissing: Boolean(focusedId) && !keep.has(focusedId),
  }
}

/**
 * 哪些节点配得上常驻标签。
 *
 * 全画必然叠成一团。这里按度数降序给到 `maxLabels` 个，
 * 其余节点悬停时才显示 —— 少画不丢信息，只是把它推迟到需要时。
 * 聚焦节点永远有标签，它是用户当前关注的对象。
 */
export function pickLabelled(nodes, edges, options = {}) {
  const degrees = options.degrees || buildDegrees(edges)
  const focusedId = options.focusedId || ''
  const pinId = options.pinId || ''
  const maxLabels = options.maxLabels ?? 22
  const degreeOf = (id) => degrees[id] || 0

  const ordered = [...nodes].sort(
    (a, b) => degreeOf(b.id) - degreeOf(a.id) || String(a.id).localeCompare(String(b.id)),
  )
  if (focusedId) {
    const index = ordered.findIndex((node) => node.id === focusedId)
    if (index > 0) ordered.unshift(ordered.splice(index, 1)[0])
  }

  const labelled = new Set()
  for (const node of ordered.slice(0, maxLabels)) labelled.add(node.id)
  if (focusedId) labelled.add(focusedId)
  if (pinId) labelled.add(pinId)
  return labelled
}

/**
 * 常驻标签额度。
 *
 * 聚焦视图本来就只有一跳邻域，读者要靠名字辨认邻居；此时把标签藏起来，
 * 悬停才显示，会让人以为标签「忽隐忽现」。小图与聚焦视图直接全标，
 * 只有大图才按比例收敛，避免几十个标签叠在一起。
 */
export function labelBudget(nodeCount, { focusMode = false } = {}) {
  if (nodeCount <= 12 || focusMode) return Math.min(nodeCount, 24)
  return Math.min(18, Math.max(8, Math.round(nodeCount * 0.45)))
}
