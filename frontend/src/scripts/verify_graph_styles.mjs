// 知识图谱状态的语义检查，G6 状态样式写错不会报错，这里直接执行 `graphLayout.js` 导出的回调并断言状态之间有可见差异 把 active 的描边写成和底色一样会让悬停看起来什么都没发生，把 selected 的描边写成一样会让选中连线没有任何反馈 用法：node scripts/verify_graph_styles.mjs

import { createEdgeOptions, createNodeOptions } from '../src/utils/graphLayout.js'

const THEME = {
  label: '#1f2937',
  muted: '#6b6153',
  surface: '#ffffff',
  line: '#d8cbb4',
  accent: '#9b2c22',
}

let failed = 0

/** 检查信息 */
function check(label, condition, detail = '') {
  if (condition) {
    console.log(`  OK   ${label}`)
  } else {
    failed += 1
    console.log(`  FAIL ${label}${detail ? `  ${detail}` : ''}`)
  }
}

/** 解析信息 */
function resolve(style, datum) {
  return typeof style === 'function' ? style(datum) : style
}

console.log('知识图谱状态样式')
console.log('='.repeat(66))

const node = createNodeOptions(THEME)
const labelledDatum = {
  id: 'person:陈嘉庚',
  data: {
    label: '陈嘉庚',
    full: '陈嘉庚先生',
    showLabel: true,
    size: 34,
    color: '#c0392b',
  },
}
const unlabelledDatum = {
  id: 'person:林鹏',
  data: {
    label: '林鹏',
    full: '林鹏教授',
    showLabel: false,
    size: 28,
    color: '#c0392b',
  },
}

const labelledStyle = resolve(node.style, labelledDatum)
const unlabelledStyle = resolve(node.style, unlabelledDatum)
check('常驻标签只在选中的节点上显示', labelledStyle.labelText === '陈嘉庚')
check('未达标签额度的节点默认不显示标签', unlabelledStyle.labelText === '')
check('标签带浅色底衬，压在连线上仍可读', labelledStyle.labelBackground === true)
check('标签位置是静态字符串（G6 会对它调用 split）', typeof labelledStyle.labelPlacement === 'string')
check('标签字号来自统一常量', labelledStyle.labelFontSize === 13)

for (const state of ['active', 'selected', 'focused']) {
  const text = resolve(node.state[state].labelText, unlabelledDatum)
  check(`${state} 状态显示全名`, text === '林鹏教授', `实际 ${text}`)
}
check('悬停只强调邻域，不提供整图压暗的 inactive 状态', node.state.inactive === undefined)
check('聚焦状态有可见描边与光晕', node.state.focused.halo === true && node.state.focused.haloLineWidth > 0)

const edge = createEdgeOptions(THEME)
const plainEdgeDatum = { data: { label: '位于', showLabel: false, emphasis: false } }
const labelledEdgeDatum = { data: { label: '位于', showLabel: true, emphasis: false } }
const focusEdgeDatum = { data: { label: '位于', showLabel: true, emphasis: true } }
const plainEdgeStyle = resolve(edge.style, plainEdgeDatum)
const labelledEdgeStyle = resolve(edge.style, labelledEdgeDatum)
const focusEdgeStyle = resolve(edge.style, focusEdgeDatum)
check('边默认带方向箭头', plainEdgeStyle.endArrow === true)
check('大图的边默认细而轻，不抢节点', plainEdgeStyle.lineWidth <= 1.2 && plainEdgeStyle.opacity < 0.8)
check('小图连线显示关系名', labelledEdgeStyle.labelText === '位于')
check(
  '画布边标签使用短名，完整谓词留给侧栏',
  resolve(edge.style, {
    data: { label: '与厦门大学思明校区隔海相望', shortLabel: '与厦门大学思明…', showLabel: true },
  }).labelText === '与厦门大学思明…',
)
check('未分配边标签的连线不显示关系名', plainEdgeStyle.labelText === '')
check('关系名有浅色底衬，压在连线上仍可读', labelledEdgeStyle.labelBackground === true)
check('边标签位置是静态字符串（G6 会对它调用 split）', typeof labelledEdgeStyle.labelPlacement === 'string')
check('边标签保持水平，不随径向连线旋转', labelledEdgeStyle.labelAutoRotate === false)
check('聚焦自我网络的边标签外移，避开中心拥挤区', focusEdgeStyle.labelPlacement === 0.78)
check(
  '聚焦自我网络的连线更清晰',
  focusEdgeStyle.lineWidth > labelledEdgeStyle.lineWidth &&
    focusEdgeStyle.opacity > labelledEdgeStyle.opacity,
)
check(
  '选中连线用强调色加粗',
  edge.state.selected.stroke === THEME.accent &&
    edge.state.selected.lineWidth > labelledEdgeStyle.lineWidth &&
    resolve(edge.state.selected.labelText, labelledEdgeDatum) === '位于',
)
check(
  '悬停连线用强调色并显示关系名，但其余连线保持原样',
  edge.state.active.stroke === THEME.accent &&
    edge.state.active.labelFill === THEME.accent &&
    edge.state.inactive === undefined,
)
check('连线有更宽的命中区，不必精确点到 1px 线', plainEdgeStyle.increasedLineWidthForHitTesting >= 8)

if (failed) {
  console.log(`\n  ${failed} 项失败 —— 状态样式退化时页面不会报错，只有这个检查会发现`)
  process.exitCode = 1
} else {
  console.log('\n  全部通过')
}

process.exit(process.exitCode ?? 0)
