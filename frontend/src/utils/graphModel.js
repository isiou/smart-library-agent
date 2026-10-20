/**
 * 图谱的数据整形：取子图、算邻域、决定标签可见性。
 *
 * 为什么这里只有数据逻辑，没有布局
 *
 * 布局与渲染交给 Cytoscape（`GraphCanvas.vue`）。这个模块只保留纯数据变换 ——
 * 它们是本项目自己的业务规则（默认展示多少个节点、聚焦时看谁的邻域、
 * 哪些节点配得上标签），与用哪个渲染库无关，所以既值得测、也应该被测。
 *
 * 回归绊线：这里曾有整套手写的力导向布局，换库后它就是死代码 —— 留着会比删掉更糟：
 * 验证脚本会继续跑它并且全绿，看起来像覆盖了图谱逻辑，实际测的是一段没人调用的代码。
 * 所以布局与渲染代码不得回到本模块。
 */

/** 一次参与渲染的节点数上限。 */
export const BUDGET_CHOICES = [30, 60, 100, 150]
export const DEFAULT_BUDGET = 30

export const TYPE_COLORS = {
  person: '#c0392b',
  place: '#2e7d32',
  org: '#1565c0',
  work: '#8e44ad',
  event: '#d68910',
  time: '#00838f',
  concept: '#6b7280',
}

export const TYPE_LABELS = {
  person: '人物',
  place: '地点',
  org: '机构',
  work: '著作',
  event: '事件',
  time: '时间',
  concept: '概念',
}

/** 节点 id 形如 `person:林鹏`。 */
export function kindOf(id) {
  return String(id).split(':')[0] || 'concept'
}

export function labelOf(id) {
  return String(id).split(':').slice(1).join(':') || String(id)
}

export function colorOf(kind) {
  return TYPE_COLORS[kind] || TYPE_COLORS.concept
}

/** 长标签在画布上要截断 —— 一条 40 字的机构名会压住整个图。 */
export function shortLabel(text, max = 14) {
  const value = String(text || '')
  return value.length > max ? `${value.slice(0, max)}…` : value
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
  const degrees = buildDegrees(edges)
  const degreeOf = (id) => degrees[id] || 0

  let visible
  if (focusedId) {
    const keep = new Set([focusedId])
    for (const edge of edges) {
      if (edge.source === focusedId) keep.add(edge.target)
      if (edge.target === focusedId) keep.add(edge.source)
    }
    visible = nodes.filter((node) => keep.has(node.id))
  } else if (nodes.length <= budget) {
    visible = nodes
  } else {
    visible = [...nodes]
      .sort((a, b) => degreeOf(b.id) - degreeOf(a.id) || String(a.id).localeCompare(String(b.id)))
      .slice(0, budget)
  }

  const keep = new Set(visible.map((node) => node.id))
  const visibleEdges = edges.filter((edge) => keep.has(edge.source) && keep.has(edge.target))

  return {
    nodes: visible,
    edges: visibleEdges,
    degrees,
    truncated: !focusedId && nodes.length > visible.length,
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
  return labelled
}

/**
 * fit 之后允许的最大缩放。
 *
 * 没有上限时小图会被放得巨大。 实测：4 个节点时 fit 到 7.45x，
 * 标签渲染成 96.8px、节点 253px；聚焦单个枢纽时 2.76x，标签 35.9px。
 * 内容小不代表要把它撑满屏幕 —— 那样反而不像一张图。
 */
export const MAX_FIT_ZOOM = 1.3

/**
 * 节点直径：随度数取平方根增长。
 *
 * 线性增长会让枢纽节点吃掉整个画布。这里的基数是量出来的：在这组布局参数下
 * fit 之后最大节点约 34px。`scripts/verify_graph_render.mjs` 直接导入这个函数，
 * 不要复制数值 —— 复制的话改了组件忘了改检查，检查会继续全绿而在测一份副本。
 */
export function nodeSizeOf(degree) {
  return 26 + Math.sqrt(degree || 0) * 4
}

/** 标签字号：`fit` 之后 zoom 通常不到 1，这个值按反推给，渲染出来才约 11px。 */
export const LABEL_FONT_SIZE = 13

/**
 * 选一个合适的布局。
 *
 * - 自我网络用 `concentric`：它按度数分层排成同心圆，聚焦节点自然落在中心，
 *   这正是「聚焦 + 上下文」想要的视觉。
 * - 全图用 `cose`：内置力导向，对几十到一两百节点足够。
 * - 节点很少时用 `circle` 即可，不会为了几个点跑一遍物理模拟。
 */
export function pickLayout(nodeCount, hasFocus) {
  // 节点很少时用 circle：把节点均匀铺在一个圆上，并有 avoidOverlap 挡重叠。
  //
  // 半径必须显式给：不给的话 Cytoscape 按视口尺寸推算，
  // 而 headless（以及容器还没量到尺寸时）没有视口可用，会算出 99x99 这种退化结果 ——
  // 4 个节点全部重叠。显式半径也让浏览器里的表现可预期。
  if (nodeCount <= 8) {
    return {
      name: 'circle',
      options: {
        padding: 46,
        radius: 130,
        avoidOverlap: true,
        spacingFactor: 1.4,
        startAngle: -Math.PI / 2,
      },
    }
  }
  if (hasFocus) {
    return {
      name: 'concentric',
      options: {
        padding: 46,
        // 34 太挤：实测聚焦单个枢纽时 10 个节点有 2 对重叠
        minNodeSpacing: 90,
        avoidOverlap: true,
        concentric: (node) => node.degree(),
        levelWidth: () => 1,
      },
    }
  }
  // 这些数值必须按 cose 的量纲来。
  // 回归绊线：把上一代手写布局的参数直接搬过来 —— nodeRepulsion 12000（cose 默认
  // 400000）、idealEdgeLength 100（默认 10）、edgeElasticity 0.35（默认 100）——
  // 斥力小一个数量级、引力大一个数量级，30 个节点被吸成 107x107 的一团，
  // 每一对都重叠（435/435），靠 fit 放大 5.82 倍显示，
  // 于是节点画出来 212px、标签被放大到 63px。
  //
  // 下面这组是对着 `scripts/verify_graph_render.mjs` 逐个试出来的：0 重叠、
  // 包围盒 791x771（fit 0.80x），字号反推 13.7 时渲染约 11px。
  return {
    name: 'cose',
    options: {
      padding: 46,
      animate: false,
      randomize: false, // 确定性：演示时可复现
      nodeRepulsion: () => 400000,
      idealEdgeLength: () => 70,
      edgeElasticity: () => 100,
      gravity: 0.9,
      numIter: 1200,
    },
  }
}
