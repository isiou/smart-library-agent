/**
 * 验证图谱的数据整形逻辑（`utils/graphModel.js`）。
 *
 * ## 为什么测这个而不是测布局
 *
 * 布局与渲染已经交给 Cytoscape。这里测的是**本项目自己的业务规则**：
 * 默认展示多少个节点、聚焦时取谁的邻域、哪些节点配得上标签。
 * 这些规则决定了图能不能读懂，且与用哪个渲染库无关。
 *
 * 早先这个脚本测的是我手写的力导向布局。换库之后那段代码已被删除 ——
 * **如果脚本还留着，它会继续全绿，但测的是一段没人调用的死代码**。
 * 那比没有验证更糟，因为它看起来像覆盖。
 *
 * 用法：node scripts/verify_graph_model.mjs
 */

import { buildDegrees, pickLabelled, pickLayout, selectSubgraph } from '../src/utils/graphModel.js'

let failed = 0
const problems = []

function check(label, condition, detail = '') {
  if (condition) {
    console.log(`  OK   ${label}`)
  } else {
    failed += 1
    problems.push(label)
    console.log(`  FAIL ${label}${detail ? `  ${detail}` : ''}`)
  }
}

// ---- 造一份形态接近真实的图：少数枢纽 + 大量长尾 ----
function makeGraph(hubCount = 5, tailCount = 120) {
  const nodes = []
  const edges = []
  const hubs = Array.from({ length: hubCount }, (_, i) => `person:hub-${i}`)
  const tails = Array.from({ length: tailCount }, (_, i) =>
    i % 3 === 0 ? `org:inst-${i}` : `person:tail-${i}`,
  )
  for (const id of [...hubs, ...tails]) nodes.push({ id })
  for (let i = 0; i < hubCount; i += 1) {
    for (let j = i + 1; j < hubCount; j += 1) {
      edges.push({ source: hubs[i], target: hubs[j], label: '合作' })
    }
  }
  tails.forEach((tail, i) => {
    edges.push({ source: tail, target: hubs[i % hubCount], label: '任职于' })
    if (i % 7 === 0) edges.push({ source: tail, target: hubs[(i + 2) % hubCount], label: '著有' })
  })
  return { nodes, edges, hubs, tails }
}

console.log('图谱数据整形验证')
console.log('='.repeat(66))

// ---- 1) 度数 ----
{
  const { nodes, edges, hubs } = makeGraph()
  const degrees = buildDegrees(edges)
  const maxId = Object.entries(degrees).sort((a, b) => b[1] - a[1])[0][0]
  check('度数统计：最高的是枢纽', hubs.includes(maxId), `实际 ${maxId}`)
  const sum = Object.values(degrees).reduce((a, b) => a + b, 0)
  check('度数之和 = 边数 x2', sum === edges.length * 2, `${sum} vs ${edges.length * 2}`)
  check('节点数正确', nodes.length === hubs.length + 120)
}

// ---- 2) 预算截断 ----
{
  const { nodes, edges } = makeGraph()
  const sub = selectSubgraph(nodes, edges, { budget: 30 })
  check('预算 30：节点数被截断到 30', sub.nodes.length === 30, `实际 ${sub.nodes.length}`)
  check('预算 30：标记为截断', sub.truncated === true)
  check('预算 30：保留的是高度数节点', sub.degrees[sub.nodes[0].id] >= sub.degrees[sub.nodes[29].id])

  const big = selectSubgraph(nodes, edges, { budget: 500 })
  check('预算大于总数：不截断', big.truncated === false && big.nodes.length === nodes.length)
}

// ---- 3) 没有悬空边 ----
{
  const { nodes, edges } = makeGraph()
  const sub = selectSubgraph(nodes, edges, { budget: 30 })
  const present = new Set(sub.nodes.map((n) => n.id))
  const dangling = sub.edges.filter((e) => !present.has(e.source) || !present.has(e.target))
  check('没有指向不可见节点的悬空边', dangling.length === 0, `${dangling.length} 条`)
}

// ---- 4) 自我网络 ----
{
  const { nodes, edges, hubs } = makeGraph()
  const target = hubs[0]
  const sub = selectSubgraph(nodes, edges, { budget: 30, focusedId: target })
  const ids = new Set(sub.nodes.map((n) => n.id))
  check('聚焦：目标一定在结果里', ids.has(target))
  check('聚焦：结果规模不受预算限制', sub.nodes.length > 30, `实际 ${sub.nodes.length}`)
  check('聚焦：不再标记为截断', sub.truncated === false)
  check(
    '聚焦：所有节点都与目标相邻',
    sub.nodes.every(
      (n) =>
        n.id === target ||
        sub.edges.some(
          (e) => (e.source === n.id && e.target === target) || (e.target === n.id && e.source === target),
        ),
    ),
  )

  // **这是「聚焦后空白」那个 bug 的回归测试**
  const missing = selectSubgraph(nodes, edges, { budget: 30, focusedId: 'person:不存在的人' })
  check('聚焦一个数据里没有的实体：可见节点为空', missing.nodes.length === 0)
  check('聚焦一个数据里没有的实体：focusMissing 为真', missing.focusMissing === true)
}

// ---- 5) 标签分级 ----
{
  const { nodes, edges, hubs } = makeGraph()
  const sub = selectSubgraph(nodes, edges, { budget: 30 })
  const labelled = pickLabelled(sub.nodes, sub.edges, { degrees: sub.degrees, maxLabels: 22 })
  check('标签数量受上限约束', labelled.size <= 22, `实际 ${labelled.size}`)

  const top5 = [...sub.nodes]
    .sort((a, b) => sub.degrees[b.id] - sub.degrees[a.id])
    .slice(0, 5)
    .map((n) => n.id)
  const covered = top5.filter((id) => labelled.has(id)).length
  // 最重要的节点读不到名字，图就等于没画
  check('度数最高的 5 个节点全部有标签', covered === 5, `实际 ${covered}/5`)

  const withFocus = pickLabelled(sub.nodes, sub.edges, {
    degrees: sub.degrees,
    focusedId: top5[0],
    maxLabels: 1,
  })
  check('聚焦节点即使超出上限也有标签', withFocus.has(top5[0]))
}

// ---- 6) 布局选择是确定性的 ----
{
  const a = JSON.stringify(pickLayout(30, false))
  const b = JSON.stringify(pickLayout(30, false))
  check('同一输入给出同一布局（演示可复现）', a === b)
  // 节点很少时用 circle 而不是 grid：grid 会把 4 个节点塞进 94x94，
  // 实测 6 对全重叠。circle 有 avoidOverlap，并且半径显式给（不给会按视口算，
  // 而容器还没量到尺寸时会退化成 99x99）。
  check('节点很少时用 circle', pickLayout(4, false).name === 'circle')
  check('circle 显式给了半径（否则会按视口推算而退化）', pickLayout(4, false).options.radius > 0)
  check('circle 开启了 avoidOverlap', pickLayout(4, false).options.avoidOverlap === true)
  check('聚焦布局也开启了 avoidOverlap', pickLayout(30, true).options.avoidOverlap === true)
  check('聚焦时用 concentric（聚焦节点落在中心）', pickLayout(30, true).name === 'concentric')
  check('全图用 cose 力导向', pickLayout(30, false).name === 'cose')
}

console.log('='.repeat(66))
if (failed) {
  console.log(`  ${failed} 项失败：${problems.join('、')}`)
  process.exitCode = 1
} else {
  console.log('  全部通过')
}
