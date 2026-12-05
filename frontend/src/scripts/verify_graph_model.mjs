// 验证图谱的数据整形逻辑，只测本项目的业务规则，即默认展示多少节点、聚焦时取谁的邻域、哪些节点配得上标签，与用哪个渲染库无关 回归绊线：脚本曾测手写的力导向布局，换库后旧布局代码必须一起删掉，否则它会继续全绿却测的是没人调用的死代码，布局代码不得回到这里或 `graphModel.js` 用法：node scripts/verify_graph_model.mjs

import {
  buildDegrees,
  focusActionForNode,
  labelBudget,
  pickLabelled,
  relationsForNode,
  selectSubgraph,
  showEdgeLabels,
} from '../src/utils/graphModel.js'

let failed = 0
const problems = []

/** 检查信息 */
function check(label, condition, detail = '') {
  if (condition) {
    console.log(`  OK   ${label}`)
  } else {
    failed += 1
    problems.push(label)
    console.log(`  FAIL ${label}${detail ? `  ${detail}` : ''}`)
  }
}

// 造一份形态接近真实的图，少数枢纽加大量长尾
/**
 * 构造图谱信息
 *
 * @param hubCount 参数值
 * @param tailCount 参数值
 *
 * @returns 处理结果
 */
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

// 1) 度数
{
  const { nodes, edges, hubs } = makeGraph()
  const degrees = buildDegrees(edges)
  const maxId = Object.entries(degrees).sort((a, b) => b[1] - a[1])[0][0]
  check('度数统计：最高的是枢纽', hubs.includes(maxId), `实际 ${maxId}`)
  const sum = Object.values(degrees).reduce((a, b) => a + b, 0)
  check('度数之和 = 边数 x2', sum === edges.length * 2, `${sum} vs ${edges.length * 2}`)
  check('节点数正确', nodes.length === hubs.length + 120)
}

// 2) 预算截断
{
  const { nodes, edges } = makeGraph()
  const sub = selectSubgraph(nodes, edges, { budget: 30 })
  check('预算 30：节点数被截断到 30', sub.nodes.length === 30, `实际 ${sub.nodes.length}`)
  check('预算 30：标记为截断', sub.truncated === true)
  check('预算 30：保留的是高度数节点', sub.degrees[sub.nodes[0].id] >= sub.degrees[sub.nodes[29].id])

  const big = selectSubgraph(nodes, edges, { budget: 500 })
  check('预算大于总数：不截断', big.truncated === false && big.nodes.length === nodes.length)
}

// 3) 孤立节点不能留在画布上
{
  const nodes = [{ id: 'time:2020' }, ...Array.from({ length: 5 }, (_, i) => ({ id: `work:p${i}` }))]
  const edges = Array.from({ length: 5 }, (_, i) => ({ source: 'time:2020', target: `work:p${i}` }))
  for (let i = 0; i < 10; i += 1) {
    nodes.push({ id: `person:c${i}` })
    edges.push({ source: `person:c${i}`, target: `person:c${(i + 1) % 10}` })
  }
  const sub = selectSubgraph(nodes, edges, { budget: 8 })
  const visible = new Set(sub.nodes.map((node) => node.id))
  check('预算挤掉邻居后，孤点被移除', !visible.has('time:2020'))
  check('移除孤点后仍补足预算', sub.nodes.length === 8, `实际 ${sub.nodes.length}`)
  check(
    '子图里没有孤立节点',
    sub.nodes.every((node) => sub.edges.some((edge) => edge.source === node.id || edge.target === node.id)),
  )
}

// 3) 没有悬空边
{
  const { nodes, edges } = makeGraph()
  const sub = selectSubgraph(nodes, edges, { budget: 30 })
  const present = new Set(sub.nodes.map((n) => n.id))
  const dangling = sub.edges.filter((e) => !present.has(e.source) || !present.has(e.target))
  check('没有指向不可见节点的悬空边', dangling.length === 0, `${dangling.length} 条`)
}

// 4) 自我网络
{
  const { nodes, edges, hubs } = makeGraph()
  const target = hubs[0]
  const sub = selectSubgraph(nodes, edges, { budget: 30, focusedId: target })
  const ids = new Set(sub.nodes.map((n) => n.id))
  check('聚焦：目标一定在结果里', ids.has(target))
  check('聚焦：结果规模受预算限制', sub.nodes.length <= 30, `实际 ${sub.nodes.length}`)
  check('聚焦：超出预算时标记为截断', sub.truncated === true)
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

  // 回归绊线：聚焦到数据里没有的实体曾渲染成空白，必须给出 focusMissing
  const missing = selectSubgraph(nodes, edges, { budget: 30, focusedId: 'person:不存在的人' })
  check('聚焦一个数据里没有的实体：可见节点为空', missing.nodes.length === 0)
  check('聚焦一个数据里没有的实体：focusMissing 为真', missing.focusMissing === true)
}

// 5) 标签分级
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

// 5.1) 标签额度，小图和聚焦视图必须全标
{
  check('12 个节点以内全部显示标签', labelBudget(10) === 10)
  check('聚焦视图全部显示标签', labelBudget(20, { focusMode: true }) === 20)
  check('聚焦视图最多 24 个标签', labelBudget(60, { focusMode: true }) === 24)
  check('大图仍按关联度收敛标签', labelBudget(60) < 60 && labelBudget(60) >= 8)
}

// 6) 点击节点必须回到后端重新查询，而不是本地 1 跳过滤
{
  const entity = focusActionForNode('person:陈嘉庚')
  check('点击人物节点：请求实体完整关系', entity.type === 'entity' && entity.name === '陈嘉庚')
  const keyword = focusActionForNode('keyword:陈嘉庚')
  check('点击关键词节点：请求关键词星形', keyword.type === 'keyword' && keyword.name === '陈嘉庚')
  const org = focusActionForNode('org:厦门大学嘉庚学院')
  check('点击机构节点：同样请求完整关系', org.type === 'entity' && org.name === '厦门大学嘉庚学院')
}

// 6.5) 边标签预算：聚焦/小图直接标关系名，大图交给悬停与选中
{
  check('聚焦自我网络显示边标签', showEdgeLabels(17, { focusMode: true }) === true)
  check('聚焦视图边太多时收敛标签', showEdgeLabels(40, { focusMode: true }) === false)
  check('小图显示边标签', showEdgeLabels(3) === true)
  check('大图不常驻边标签', showEdgeLabels(71) === false)
  check('空图不显示边标签', showEdgeLabels(0) === false)
}

// 7) 关系列表必须区分出边与入边：同一个谓词两边都能出现
{
  const edges = [
    { source: 'place:厦门市', target: 'place:福建省', label: '位于' },
    { source: 'place:海沧区', target: 'place:厦门市', label: '位于' },
  ]
  const relations = relationsForNode(edges, 'place:厦门市')
  check('选出当前节点的全部关系', relations.length === 2)
  check(
    '出边：当前实体是主语',
    relations[0].outbound === true &&
      relations[0].otherLabel === '福建省' &&
      relations[0].fullLabel === '厦门市 位于 福建省',
    relations[0].fullLabel,
  )
  check(
    '入边：当前实体是宾语',
    relations[1].outbound === false &&
      relations[1].otherLabel === '海沧区' &&
      relations[1].fullLabel === '海沧区 位于 厦门市',
    relations[1].fullLabel,
  )
  check('没有选中节点时关系为空', relationsForNode(edges, '').length === 0)
}

// 8) 关键词锚点不能被节点预算挤掉
{
  const nodes = Array.from({ length: 40 }, (_, index) => ({ id: `concept:n${index}` }))
  const edges = Array.from({ length: 39 }, (_, index) => ({
    source: 'concept:n0',
    target: `concept:n${index + 1}`,
  }))
  const withPin = selectSubgraph(nodes, edges, { budget: 30, pinId: 'concept:n39' })
  check(
    '关键词锚点在预算内',
    withPin.nodes.some((node) => node.id === 'concept:n39'),
  )
  const labels = pickLabelled(withPin.nodes, withPin.edges, { pinId: 'concept:n39' })
  check('关键词锚点始终有标签', labels.has('concept:n39'))
}

console.log('='.repeat(66))
if (failed) {
  console.log(`  ${failed} 项失败：${problems.join('、')}`)
  process.exitCode = 1
} else {
  console.log('  全部通过')
}
