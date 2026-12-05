/** 知识图谱的渲染尺度与布局配置（AntV G6 v5） */

export const GRAPH_CANVAS = {
  width: 1030,
  height: 760,
  padding: 46,
}

/** fit 之后允许的最大缩放 */
export const MAX_FIT_ZOOM = 1.1

/** 节点直径：随度数取平方根增长，避免枢纽节点吃掉整个画布 */
export function nodeSizeOf(degree) {
  return 26 + Math.sqrt(degree || 0) * 4
}

/** 常驻节点标签的最大宽度 */
export const LABEL_MAX_WIDTH = 110

/** 环形排布（圆环 / 同心圆外环）上相邻「带标签节点」所需的最小弦长 */
export function minRingChord(nodeCount) {
  return 140 / (2 * Math.sin(Math.PI / Math.max(nodeCount, 3)))
}

/** 常驻标签字号；G6 的 canvas 会随视口缩放，fit 后实际约 11–12px */
export const LABEL_FONT_SIZE = 13

/** 确定性随机数：演示与回归检查都需要同一份数据排出同一张图 */
function seededRandom(seed = 20260404) {
  let state = seed >>> 0
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0
    return state / 4294967296
  }
}

/** 选一个 G6 布局
 * @param nodeCount 参数值
 * @param hasFocus 参数值
 * @param options 参数值
 */
export function pickGraphLayout(nodeCount, hasFocus, options = {}) {
  const focusedId = options.focusedId || ''
  const width = options.width || GRAPH_CANVAS.width
  const height = options.height || GRAPH_CANVAS.height
  const sizeOf = (node) => Number(node?.data?.size) || nodeSizeOf(node?.data?.degree || 0)

  // 聚焦优先于小图圆环：聚焦节点固定在中心、邻居按关联度分层； 圆环会把聚焦节点排在环上，无法辨识当前关注的对象
  if (hasFocus) {
    // 同心圆的环半径由「节点尺寸逐层累加」决定，不读 radius 参数， 因此自我网络只有几个节点时内容会缩成一簇悬在画布中央， 而 fit 又被 MAX_FIT_ZOOM 限住不能放大
    const focusNodes = options.focusNodes || []
    let scale = 1
    if (focusNodes.length > 1) {
      const sizes = new Map(focusNodes.map((node) => [node.id, Number(node?.data?.size) || 30]))
      const sorted = focusNodes
        .map((node) => ({
          id: node.id,
          value: node.id === focusedId ? Number.MAX_SAFE_INTEGER : Number(node?.data?.degree) || 0,
        }))
        .sort((a, b) => b.value - a.value)
      const maxLevelDiff = 2
      const levels = [[sorted[0]]]
      for (const item of sorted.slice(1)) {
        const first = levels[levels.length - 1][0]
        if (Math.abs(first.value - item.value) >= maxLevelDiff) levels.push([item])
        else levels[levels.length - 1].push(item)
      }
      const maxSizeOfLevel = (level) => Math.max(...level.map((item) => sizes.get(item.id) || 30))
      let natural = 0
      for (let i = 0; i < levels.length - 1; i++) {
        natural += (maxSizeOfLevel(levels[i]) + maxSizeOfLevel(levels[i + 1])) / 2
      }
      const target = Math.min(width, height) * 0.35
      // 外环还要满足标签安全弦长：按「节点最多的一层」计 —— 层间节点是分开的， 用总节点数会把多层的枢纽自我网络撑到缩放跌破下限
      const largestLevel = Math.max(...levels.map((level) => level.length))
      const minRing = minRingChord(largestLevel)
      if (natural > 0) {
        // 上限不能太高：concentric 用 layout nodeSize 反推环半径，乘 6 会把 18 个邻居撑到半径 800px，fit 后标签只剩 6px
        scale = Math.min(2.6, Math.max(1, target / natural, minRing / natural))
      }
    }
    return {
      type: 'concentric',
      animate: false,
      preLayout: false,
      preventOverlap: true,
      nodeSize: (node) => (sizeOf(node) + 18) * scale,
      sortBy: (node) => (node.id === focusedId ? Number.MAX_SAFE_INTEGER : node?.data?.degree || 0),
      // equidistant 会把环距拉到远超内容；关掉后内容铺得紧凑，fit 也不会缩到 0.5
      equidistant: false,
      startAngle: -Math.PI / 2,
      clockwise: true,
      maxLevelDiff: 2,
    }
  }

  if (nodeCount <= 8) {
    return {
      type: 'circular',
      animate: false,
      preLayout: false,
      // 半径显式给且随节点数增长：不给会按视口推算，容器尺寸未就绪时会退化为重叠布局
      radius: Math.max(220, Math.ceil(minRingChord(nodeCount))),
      startAngle: -Math.PI / 2,
      // endAngle 必须跟着 startAngle 走：默认值 2π 是绝对角，startAngle 给 -π/2 时扫掠角会变成 450°，节点绕环重叠错布、出现病态小间隙，长标签互相压住
      endAngle: Math.PI * 1.5,
      clockwise: true,
    }
  }

  // 大图再铺开就会把标签压到不可读；小图不铺开又会叠在画布中央
  const linkDistance = Math.max(120, 290 - nodeCount * 1.3)
  const nodeStrength = -Math.max(120, 310 - nodeCount * 1.2)

  return {
    type: 'd3-force',
    animate: false,
    // G6 默认会在绘制前跑一次 preLayout、绘制后再跑一次；对 d3-force 等于把同一份 数据模拟两遍，第二次从上一次的铺开位置继续，内容会被撑大一倍
    preLayout: false,
    iterations: 320,
    maxIteration: 320,
    minMovement: 0.5,
    // 长尾节点靠向心力留在一屏内
    linkDistance,
    nodeStrength,
    distanceMin: 36,
    distanceMax: 1600,
    preventOverlap: true,
    nodeSize: (node) => sizeOf(node) + 18,
    collideStrength: 0.95,
    collideIterations: 2,
    center: { x: width / 2, y: height / 2, strength: 0.15 },
    alphaDecay: 0.04,
    velocityDecay: 0.36,
    alphaMin: 0.001,
    randomSource: seededRandom(),
  }
}

/** 节点样式
 * @param theme 参数值
 */
export function createNodeOptions(theme) {
  return {
    type: 'circle',
    style: (datum) => {
      const data = datum.data || {}
      return {
        size: data.size,
        fill: data.color,
        stroke: theme.surface,
        lineWidth: 1.5,
        cursor: 'pointer',
        labelText: data.showLabel ? data.label : '',
        labelFill: theme.label,
        labelFontSize: LABEL_FONT_SIZE,
        labelFontFamily: "'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif",
        // labelPlacement 必须是静态字符串：G6 在解析样式前就会按字符串拆位置， 写成回调会抛 `placement.split is not a function`，然后整张图退回网格
        labelPlacement: 'bottom',
        labelOffsetY: 3,
        labelBackground: true,
        labelBackgroundFill: theme.surface,
        labelBackgroundOpacity: 0.9,
        labelBackgroundPadding: [2, 4, 2, 4],
        labelBackgroundRadius: 2,
        labelMaxWidth: LABEL_MAX_WIDTH,
        labelWordWrap: true,
        labelLineHeight: 14,
      }
    },
    state: {
      active: {
        labelText: (datum) => datum.data?.full || '',
        labelFontSize: LABEL_FONT_SIZE + 0.5,
        labelFontWeight: 600,
        lineWidth: 3,
        stroke: theme.label,
      },
      selected: {
        labelText: (datum) => datum.data?.full || '',
        labelFontSize: LABEL_FONT_SIZE + 0.5,
        labelFontWeight: 600,
        lineWidth: 3,
        stroke: theme.accent,
        halo: true,
        haloStroke: theme.accent,
        haloLineWidth: 10,
      },
      focused: {
        labelText: (datum) => datum.data?.full || '',
        labelFontSize: LABEL_FONT_SIZE + 1,
        labelFontWeight: 600,
        lineWidth: 3.5,
        stroke: theme.accent,
        halo: true,
        haloStroke: theme.accent,
        haloLineWidth: 14,
      },
    },
  }
}

/** 边样式
 * @param theme 参数值
 */
export function createEdgeOptions(theme) {
  return {
    type: 'quadratic',
    style: (datum) => {
      const data = datum?.data || {}
      const emphasized = Boolean(data.emphasis)
      const labelled = Boolean(data.showLabel)
      return {
        stroke: theme.muted,
        lineWidth: emphasized ? 1.7 : labelled ? 1.4 : 1.1,
        // 有边标签的图需要连线和文字都更实；大图仍保持轻，避免遮住节点
        opacity: emphasized ? 0.62 : labelled ? 0.5 : 0.34,
        endArrow: true,
        endArrowSize: emphasized ? 7 : 6,
        endArrowFill: theme.muted,
        endArrowStroke: theme.muted,
        increasedLineWidthForHitTesting: 12,
        cursor: 'pointer',
        labelText: labelled ? data.shortLabel || data.label : '',
        labelFill: theme.muted,
        labelFontSize: 12,
        labelFontFamily: "'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', sans-serif",
        labelBackground: true,
        labelBackgroundFill: theme.surface,
        labelBackgroundOpacity: 0.92,
        labelBackgroundPadding: [1, 4, 1, 4],
        labelBackgroundRadius: 2,
        // 聚焦自我网络的边从中心放射，标签放到 0.78 处，弦长更大、离开中心拥挤区； 其它图居中
        labelPlacement: emphasized ? 0.78 : 'center',
        // 径向边的标签若跟着连线旋转，中文要歪头读；统一保持水平
        labelAutoRotate: false,
        labelMaxWidth: 120,
      }
    },
    state: {
      active: {
        stroke: theme.accent,
        lineWidth: 2,
        opacity: 1,
        endArrowFill: theme.accent,
        endArrowStroke: theme.accent,
        labelText: (datum) => datum.data?.label || '',
        labelFill: theme.accent,
        labelFontWeight: 600,
      },
      selected: {
        stroke: theme.accent,
        lineWidth: 2.4,
        opacity: 1,
        endArrowFill: theme.accent,
        endArrowStroke: theme.accent,
        labelText: (datum) => datum.data?.label || '',
        labelFill: theme.accent,
        labelFontWeight: 600,
      },
    },
  }
}
