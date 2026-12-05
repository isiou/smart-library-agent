// 图谱布局质量的回归检查，用 G6 使用的同一份布局配置跑无头布局，测量重叠、包围盒与按 fit 上限换算后的标签与节点像素 布局参数错了没有任何东西会报错，页面照常渲染只是节点叠成一团、标签一个都看不见 参数从 `src/utils/graphLayout.js` 与 `graphModel.js` 导入而不在此复制，复制后改了组件忘了改检查会继续通过，那是在测副本 用法：node scripts/verify_graph_render.mjs

import { CircularLayout, ConcentricLayout, D3ForceLayout, RadialLayout } from '@antv/layout'

import { labelBudget, labelOf, pickLabelled, selectSubgraph } from '../src/utils/graphModel.js'
import {
  GRAPH_CANVAS,
  LABEL_FONT_SIZE,
  LABEL_MAX_WIDTH,
  MAX_FIT_ZOOM,
  nodeSizeOf,
  pickGraphLayout,
} from '../src/utils/graphLayout.js'

const LAYOUTS = {
  circular: CircularLayout,
  concentric: ConcentricLayout,
  'd3-force': D3ForceLayout,
  radial: RadialLayout,
}

// 验收区间，超出即视为退化
const ACCEPT = {
  maxOverlaps: 0,
  maxLabelCollisions: 0,
  labelPx: [7, 18],
  maxNodePx: [16, 80],
  minZoom: 0.3,
}

let failed = 0

/** fail信息 */
function fail(message) {
  failed += 1
  console.log(`  FAIL ${message}`)
}

/** ok信息 */
function ok(message) {
  console.log(`  OK   ${message}`)
}

// 形态模仿真实数据的幂律分布，少数枢纽加大量长尾
/**
 * synthetic图谱信息
 *
 * @param tails 参数值
 * @param hubs 参数值
 *
 * @returns 处理结果
 */
function syntheticGraph(tails = 25, hubs = 5) {
  const nodes = []
  const edges = []
  const hubIds = Array.from({ length: hubs }, (_, i) => `person:hub-${i}`)
  const tailIds = Array.from({ length: tails }, (_, i) => (i % 3 === 0 ? `org:inst-${i}` : `work:paper-${i}`))
  for (const id of [...hubIds, ...tailIds]) nodes.push({ id })
  for (let i = 0; i < hubs; i += 1) {
    for (let j = i + 1; j < hubs; j += 1) edges.push({ source: hubIds[i], target: hubIds[j] })
  }
  tailIds.forEach((tail, i) => {
    edges.push({ source: tail, target: hubIds[i % hubs] })
    if (i % 5 === 0) edges.push({ source: tail, target: hubIds[(i + 2) % hubs] })
  })
  return { nodes, edges }
}

// 跑一次真实布局并测量显示质量
/**
 * 运行信息
 *
 * @param label 参数值
 * @param graph 参数值
 * @param budget 参数值
 * @param focusedId 参数值
 *
 * @returns 处理结果
 */
async function run(label, graph, budget = 30, focusedId = '') {
  const sub = selectSubgraph(graph.nodes, graph.edges, { budget, focusedId })
  const nodes = sub.nodes.map((node) => ({
    id: node.id,
    data: {
      size: nodeSizeOf(sub.degrees[node.id] || 0),
      degree: sub.degrees[node.id] || 0,
    },
  }))
  const edges = sub.edges.map((edge, index) => ({
    id: `e${index}`,
    source: edge.source,
    target: edge.target,
  }))
  const options = pickGraphLayout(nodes.length, Boolean(focusedId), {
    focusedId,
    width: GRAPH_CANVAS.width,
    height: GRAPH_CANVAS.height,
    // 聚焦视图的尺寸自适应需要节点尺寸与度数，与组件侧同一份推导
    focusNodes: nodes,
  })
  const LayoutClass = LAYOUTS[options.type]
  if (!LayoutClass) throw new Error(`未知布局：${options.type}`)
  const layout = new LayoutClass(options)
  await layout.execute({ nodes, edges }, options)

  const positions = new Map()
  layout.forEachNode((node) => positions.set(node.id, { x: node.x, y: node.y }))

  let overlaps = 0
  for (let i = 0; i < nodes.length; i += 1) {
    for (let j = i + 1; j < nodes.length; j += 1) {
      const a = positions.get(nodes[i].id)
      const b = positions.get(nodes[j].id)
      const distance = Math.hypot(a.x - b.x, a.y - b.y)
      if (distance < (nodes[i].data.size + nodes[j].data.size) / 2) overlaps += 1
    }
  }

  // 标签碰撞检查覆盖标签压节点与标签压标签，只查圆环与同心圆，这两种排布标签密集且重叠正是读者看到的问题 d3-force 大图的标签按额度收敛，改由 verify_graph_styles 的标签数量约束把关
  let labelCollisions = null
  if (options.type === 'circular' || options.type === 'concentric') {
    const labelled = pickLabelled(sub.nodes, sub.edges, {
      degrees: sub.degrees,
      focusedId,
      pinId: '',
      maxLabels: labelBudget(sub.nodes.length, { focusMode: Boolean(focusedId) }),
    })
    const sizeOfId = (id) => nodeSizeOf(sub.degrees[id] || 0)
    // 与 G6 渲染一致，标签在节点正下方，labelPlacement 为 bottom，宽度受 LABEL_MAX_WIDTH 限制，按字符数估算并留出底衬内边距
    const boxes = []
    for (const node of sub.nodes) {
      if (!labelled.has(node.id) && node.id !== focusedId) continue
      const point = positions.get(node.id)
      if (!point) continue
      const text = labelOf(node.id)
      const w = Math.min(LABEL_MAX_WIDTH, text.length * LABEL_FONT_SIZE) + 8
      const h = LABEL_FONT_SIZE + 6
      boxes.push({
        id: node.id,
        x: point.x,
        y: point.y + sizeOfId(node.id) / 2 + 3 + h / 2,
        w,
        h,
      })
    }
    const circles = sub.nodes.map((node) => {
      const point = positions.get(node.id)
      return { id: node.id, x: point.x, y: point.y, r: sizeOfId(node.id) / 2 }
    })
    labelCollisions = 0
    for (const box of boxes) {
      for (const circle of circles) {
        const cx = Math.max(box.x - box.w / 2, Math.min(circle.x, box.x + box.w / 2))
        const cy = Math.max(box.y - box.h / 2, Math.min(circle.y, box.y + box.h / 2))
        if (Math.hypot(cx - circle.x, cy - circle.y) < circle.r) {
          labelCollisions += 1
          break
        }
      }
    }
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i]
        const b = boxes[j]
        if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 && Math.abs(a.y - b.y) < (a.h + b.h) / 2) {
          labelCollisions += 1
        }
      }
    }
  }

  const xs = [...positions.values()].map((point) => point.x)
  const ys = [...positions.values()].map((point) => point.y)
  const contentW = Math.max(...xs) - Math.min(...xs) + GRAPH_CANVAS.padding * 2
  const contentH = Math.max(...ys) - Math.min(...ys) + GRAPH_CANVAS.padding * 2
  const zoom = Math.min(GRAPH_CANVAS.width / contentW, GRAPH_CANVAS.height / contentH, MAX_FIT_ZOOM)
  const maxSize = Math.max(...nodes.map((node) => node.data.size))
  layout.destroy()

  return {
    label,
    layout: options.type,
    nodes: nodes.length,
    overlaps,
    labelCollisions,
    zoom,
    labelPx: LABEL_FONT_SIZE * zoom,
    maxNodePx: maxSize * zoom,
    contentW,
    contentH,
  }
}

/**
 * report信息
 *
 * @param result 参数值
 */
function report(result) {
  const collisionText = result.labelCollisions === null ? '—' : `${result.labelCollisions} 处`
  console.log(
    `  ${result.label}（${result.layout}，${result.nodes} 节点）\n` +
      `    重叠 ${result.overlaps} 对 · 标签碰撞 ${collisionText} · fit ${result.zoom.toFixed(2)}x · ` +
      `标签 ${result.labelPx.toFixed(1)}px · 最大节点 ${result.maxNodePx.toFixed(0)}px · ` +
      `包围盒 ${result.contentW.toFixed(0)}x${result.contentH.toFixed(0)}`,
  )

  if (result.overlaps > ACCEPT.maxOverlaps) {
    fail(`${result.label}：${result.overlaps} 对节点重叠。节点叠在一起时图是读不了的。`)
  }
  if (result.labelCollisions !== null && result.labelCollisions > ACCEPT.maxLabelCollisions) {
    fail(
      `${result.label}：${result.labelCollisions} 处标签与节点/标签相撞。` +
        '长地名标签压到节点上时读者读不出任何一个名字。',
    )
  }
  if (result.labelPx < ACCEPT.labelPx[0] || result.labelPx > ACCEPT.labelPx[1]) {
    fail(
      `${result.label}：标签渲染成 ${result.labelPx.toFixed(1)}px，超出可读区间 ` +
        `${ACCEPT.labelPx.join('–')}px（字号或布局铺开的程度需要调）`,
    )
  }
  if (result.maxNodePx < ACCEPT.maxNodePx[0] || result.maxNodePx > ACCEPT.maxNodePx[1]) {
    fail(
      `${result.label}：最大节点渲染成 ${result.maxNodePx.toFixed(0)}px，超出 ${ACCEPT.maxNodePx.join('–')}px`,
    )
  }
  if (result.zoom < ACCEPT.minZoom) {
    fail(`${result.label}：fit 缩放只有 ${result.zoom.toFixed(2)}x，内容铺得离画布太远`)
  }
}

/**
 * main信息
 */
async function main() {
  console.log('图谱渲染质量（用 graphLayout.js 里的真实参数跑无头布局）')
  console.log('='.repeat(74))

  const small = syntheticGraph(25, 5)
  const large = syntheticGraph(140, 12)

  const chineseNeighbors = {
    nodes: [
      { id: 'org:厦门大学嘉庚学院' },
      ...Array.from({ length: 17 }, (_, i) => ({
        id: `org:${['厦门大学漳州校区', '厦门大学思明校区', '漳州招商局经济技术开发区', '厦门嘉庚教育发展有限公司', '福建漳州招商局经济技术开发区', '嘉庚精神', '陈嘉庚', '卢昌义', '黄瑞霖'][i % 9]}${i}`,
      })),
    ],
    edges: Array.from({ length: 17 }, (_, i) => ({
      source: `org:${['厦门大学漳州校区', '厦门大学思明校区', '漳州招商局经济技术开发区', '厦门嘉庚教育发展有限公司', '福建漳州招商局经济技术开发区', '嘉庚精神', '陈嘉庚', '卢昌义', '黄瑞霖'][i % 9]}${i}`,
      target: 'org:厦门大学嘉庚学院',
    })),
  }
  const results = [
    await run('默认子图（30 节点）', small),
    await run('较大子图（100 节点）', large, 100),
    await run('聚焦单个枢纽', small, 30, 'person:hub-0'),
    await run('聚焦：18 个中文邻居', chineseNeighbors, 30, 'org:厦门大学嘉庚学院'),
    await run('节点很少（4 个）', syntheticGraph(3, 1), 30),
  ]

  console.log()
  for (const result of results) report(result)

  console.log()
  if (failed) {
    console.log(`  ${failed} 项不达标 —— 布局参数退化时页面不会报错，只有这个检查会发现`)
    process.exitCode = 1
  } else {
    console.log('  全部达标')
  }
}

await main()
process.exit(process.exitCode ?? 0)
