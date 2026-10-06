/**
 * 图谱渲染质量的回归检查。
 *
 * ## 为什么要有它
 *
 * 布局参数错了的时候，**没有任何东西会报错**：页面照常渲染，只是节点叠成一团、
 * 标签一个都看不见。实际发生过 —— 手写布局的数值被直接搬进 Cytoscape 的 cose，
 * 两者量纲完全不同：
 *
 *   | 参数            | 搬过来的值 | cose 默认 |
 *   | --------------- | ---------- | --------- |
 *   | nodeRepulsion   | 12,000     | 400,000   |
 *   | idealEdgeLength | 100        | 10        |
 *   | edgeElasticity  | 0.35       | 100       |
 *
 * 结果 30 个节点**每一对都重叠（435/435）**，内容挤在 107x107，靠 fit 放大 5.8 倍显示，
 * 节点画出来 212px、标签被放大到 63px。构建、prettier、551 个测试、SSR 检查全绿。
 *
 * ## 它必须用真实的参数
 *
 * 参数从 `src/utils/graphModel.js` **直接导入**，不在这里复制一份。
 * 复制的话，改了组件而忘了改这里，检查会继续通过 —— 那是在测副本，
 * 比没有检查更糟，因为它看起来像覆盖了。
 *
 * 用法：
 *   node scripts/verify_graph_render.mjs            # 回归检查（CI 用）
 *   node scripts/verify_graph_render.mjs --sweep    # 额外扫一遍候选参数，供调参用
 */

import cytoscape from 'cytoscape'

import { MAX_FIT_ZOOM, pickLayout, selectSubgraph } from '../src/utils/graphModel.js'

// 与 GraphCanvas.vue 的 .canvas 和节点样式一致
const CANVAS_W = 1030
const CANVAS_H = 700
const FONT_SIZE = 13
// 与 GraphCanvas.vue 的 sizeOf 一致
const sizeOf = (degree) => 26 + Math.sqrt(degree || 0) * 4

/** 验收区间。超出即视为退化。 */
const ACCEPT = {
  maxOverlaps: 0,
  labelPx: [7, 18],
  maxNodePx: [16, 80],
  minZoom: 0.3,
}

let failed = 0

function fail(message) {
  failed += 1
  console.log(`  FAIL ${message}`)
}

function ok(message) {
  console.log(`  OK   ${message}`)
}

function degreeOf(edges) {
  const map = {}
  for (const e of edges) {
    map[e.source] = (map[e.source] || 0) + 1
    map[e.target] = (map[e.target] || 0) + 1
  }
  return map
}

/** 形态模仿真实数据：少数枢纽 + 大量长尾（幂律）。 */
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

/** 跑一次布局并测量显示质量。 */
function run(label, graph, budget = 30, focusedId = '') {
  const sub = selectSubgraph(graph.nodes, graph.edges, { budget, focusedId })
  const degrees = sub.degrees || degreeOf(graph.edges)

  const elements = [
    ...sub.nodes.map((n) => ({
      group: 'nodes',
      data: { id: n.id, size: sizeOf(degrees[n.id] || 0) },
    })),
    ...sub.edges.map((e, i) => ({
      group: 'edges',
      data: { id: `e${i}`, source: e.source, target: e.target },
    })),
  ]

  const cy = cytoscape({ headless: true, elements })
  const layout = pickLayout(sub.nodes.length, Boolean(focusedId))
  cy.layout({ ...layout.options, name: layout.name, fit: false, animate: false }).run()

  const ns = cy.nodes()
  let overlaps = 0
  for (let i = 0; i < ns.length; i += 1) {
    for (let j = i + 1; j < ns.length; j += 1) {
      const d = Math.hypot(
        ns[i].position('x') - ns[j].position('x'),
        ns[i].position('y') - ns[j].position('y'),
      )
      if (d < (ns[i].data('size') + ns[j].data('size')) / 2) overlaps += 1
    }
  }

  const bb = cy.elements().boundingBox()
  const padding = layout.options.padding ?? 46
  const contentW = bb.w + padding * 2
  const contentH = bb.h + padding * 2
  // 与组件一致：fit 之后还要受 MAX_FIT_ZOOM 限制
  const zoom = Math.min(CANVAS_W / contentW, CANVAS_H / contentH, MAX_FIT_ZOOM)
  const maxSize = Math.max(...ns.map((n) => n.data('size')))
  const result = {
    label,
    layout: layout.name,
    nodes: sub.nodes.length,
    overlaps,
    zoom,
    labelPx: FONT_SIZE * zoom,
    maxNodePx: maxSize * zoom,
    contentW,
    contentH,
  }
  cy.destroy()
  return result
}

function report(r) {
  console.log(
    `  ${r.label}（${r.layout}，${r.nodes} 节点）\n` +
      `    重叠 ${r.overlaps} 对 · fit ${r.zoom.toFixed(2)}x · ` +
      `标签 ${r.labelPx.toFixed(1)}px · 最大节点 ${r.maxNodePx.toFixed(0)}px · ` +
      `包围盒 ${r.contentW.toFixed(0)}x${r.contentH.toFixed(0)}`,
  )

  if (r.overlaps > ACCEPT.maxOverlaps) {
    fail(`${r.label}：${r.overlaps} 对节点重叠。节点叠在一起时图是读不了的。`)
  }
  if (r.labelPx < ACCEPT.labelPx[0] || r.labelPx > ACCEPT.labelPx[1]) {
    fail(
      `${r.label}：标签渲染成 ${r.labelPx.toFixed(1)}px，超出可读区间 ` +
        `${ACCEPT.labelPx.join('–')}px（字号或布局铺开的程度需要调）`,
    )
  }
  if (r.maxNodePx < ACCEPT.maxNodePx[0] || r.maxNodePx > ACCEPT.maxNodePx[1]) {
    fail(`${r.label}：最大节点渲染成 ${r.maxNodePx.toFixed(0)}px，超出 ${ACCEPT.maxNodePx.join('–')}px`)
  }
  if (r.zoom < ACCEPT.minZoom) {
    fail(`${r.label}：fit 缩放只有 ${r.zoom.toFixed(2)}x，内容铺得离画布太远`)
  }
}

console.log('图谱渲染质量（用 graphModel.js 里的真实参数跑 headless 布局）')
console.log('='.repeat(74))

const small = syntheticGraph(25, 5)
const large = syntheticGraph(140, 12)

const results = [
  run('默认子图（30 节点）', small),
  run('较大子图（100 节点）', large, 100),
  run('聚焦单个枢纽', small, 30, 'person:hub-0'),
  run('节点很少（4 个）', syntheticGraph(3, 1), 30),
]

console.log()
for (const r of results) report(r)

console.log()
if (failed) {
  console.log(`  ${failed} 项不达标 —— 布局参数退化时页面不会报错，只有这个检查会发现`)
  process.exitCode = 1
} else {
  console.log('  全部达标')
}

process.exit(process.exitCode ?? 0)
