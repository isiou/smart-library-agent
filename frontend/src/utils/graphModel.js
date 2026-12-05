/** 图谱的数据整形：取子图、算邻域、决定标签可见性 */
// 守卫脚本用 Node 原生 ESM 直接导入本文件，不会像 Vite 那样补全后缀； 这里必须写全 .js，否则 verify_graph_model.mjs 会 ERR_MODULE_NOT_FOUND
import { GRAPH_TYPE_COLORS } from './chartTheme.js'

/** 一次参与渲染的节点数上限 */
export const BUDGET_CHOICES = [30, 60, 100, 150]
export const DEFAULT_BUDGET = 30

/** 节点类型色统一登记在 chartTheme.js，这里保留兼容导出供画布与视图取用 */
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

/** 节点 id 形如 `person:林鹏` */
export function kindOf(id) {
  return String(id).split(':')[0] || 'concept'
}

/** 节点 id 的显示名：去掉类型前缀后的剩余部分，冒号可以出现多次 */
export function labelOf(id) {
  return String(id).split(':').slice(1).join(':') || String(id)
}

/** 点击节点应该请求什么 */
export function focusActionForNode(nodeId) {
  const kind = kindOf(nodeId)
  return {
    type: kind === 'keyword' ? 'keyword' : 'entity',
    name: labelOf(nodeId),
  }
}

/** 类型对应的颜色；未知类型统一用 concept 的颜色，避免画布出现透明节点 */
export function colorOf(kind) {
  return TYPE_COLORS[kind] || TYPE_COLORS.concept
}

/** 长标签在画布上要截断 —— 一条 40 字的机构名会压住整个图 */
export function shortLabel(text, max = 14) {
  const value = String(text || '')
  return value.length > max ? `${value.slice(0, max)}…` : value
}

/** 选中节点的关系列表，保留方向
 * @param edges 参数值
 * @param nodeId 参数值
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

/** 画布上是否给每条边显示关系名 */
export function showEdgeLabels(edgeCount, { focusMode = false } = {}) {
  const limit = focusMode ? 36 : 24
  return Number(edgeCount) > 0 && Number(edgeCount) <= limit
}

/** 每个节点出现的次数（作为边的任一端都算） */
export function buildDegrees(edges) {
  const degrees = {}
  for (const edge of edges) {
    degrees[edge.source] = (degrees[edge.source] || 0) + 1
    degrees[edge.target] = (degrees[edge.target] || 0) + 1
  }
  return degrees
}

/** 取当前要展示的子图
 * @param nodes 参数值
 * @param edges 参数值
 * @param options 参数值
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
    // 聚焦也要遵守预算：度数极高的年份/机构实体可能有数百个邻居， 全部塞进同心圆会重叠成实心圆盘；保留焦点与关键词锚点，再按关联度补足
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
    // 关键词节点通常度数只有 1，按度数排序会被预算挤掉；它是当前视图的锚点， 必须像聚焦节点一样拥有保留席位
    const pinned = pinId && nodes.some((node) => node.id === pinId)
    const rest = ordered.filter((node) => node.id !== pinId)
    visible = pinned
      ? [...ordered.filter((node) => node.id === pinId), ...rest.slice(0, budget - 1)]
      : ordered.slice(0, budget)
  }

  /** 预算先按节点度数取，再删两端不都在子图里的边 */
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
    /** 聚焦目标不在数据里时标记缺失，界面据此给出提示而不是显示空白 */
    focusMissing: Boolean(focusedId) && !keep.has(focusedId),
  }
}

/** 哪些节点配得上常驻标签
 * @param nodes 参数值
 * @param edges 参数值
 * @param options 参数值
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

/** 常驻标签额度 */
export function labelBudget(nodeCount, { focusMode = false } = {}) {
  if (nodeCount <= 12 || focusMode) return Math.min(nodeCount, 24)
  return Math.min(18, Math.max(8, Math.round(nodeCount * 0.45)))
}
