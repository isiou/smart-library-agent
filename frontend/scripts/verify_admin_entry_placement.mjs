/**
 * 检查管理操作入口是否放在「问题出现的地方」。
 *
 * 为什么需要它
 *
 * 回归绊线：「建立向量索引」曾放在知识图谱 tab 的筛选栏里，而「未索引」标签在
 * 特藏资源 tab 的卡片上。后端端点、API 函数、按钮全都在，构建与测试也全过，
 * 但用户找不到它 —— 问题出现在一个地方，解决它的入口在另一个地方。
 *
 * 「后端有能力但前端没有入口」有两种形态：
 *   1) 没有入口
 *   2) 入口在用户不会去看的地方
 *
 * 这个检查固定的是：页面级的管理操作必须在页头、对所有 tab 可见。
 *
 * 用法：node scripts/verify_admin_entry_placement.mjs
 */

import fs from 'node:fs'

const FILE = 'src/views/SpecialCollectionView.vue'

// 页面级管理操作：它们不属于任何一个 tab，必须在页头
const PAGE_LEVEL_ACTIONS = [{ binding: '@click="reindexAll"', label: '建立向量索引' }]

const src = fs.readFileSync(FILE, 'utf-8')
// 先清掉注释再找入口：被注释掉的代码不该算「入口存在」。HTML 注释替换成等量空格，
// 保留换行，错误行号仍指向原文件。
const lines = src
  .replace(/<!--[\s\S]*?-->/g, (comment) => comment.replace(/[^\n]/g, ' '))
  .replace(/^\s*\/\/.*$/gm, '')
  .split('\n')

const problems = []

function lineOf(needle, from = 1) {
  for (let i = from - 1; i < lines.length; i += 1) {
    if (lines[i].includes(needle)) return i + 1
  }
  return null
}

/** 找到每个 `<section v-if="tab === 'x'">` 的行号区间。 */
function tabSections() {
  const out = []
  lines.forEach((line, index) => {
    if (!/<section v-if="tab === /.test(line)) return
    const start = index + 1
    let depth = 0
    let end = null
    for (let i = index; i < lines.length; i += 1) {
      depth += (lines[i].match(/<section/g) || []).length
      depth -= (lines[i].match(/<\/section>/g) || []).length
      if (depth <= 0) {
        end = i + 1
        break
      }
    }
    const tabMatch = /tab === '(\w+)'/.exec(line)
    out.push({ label: tabMatch ? tabMatch[1] : '?', start, end })
  })
  return out
}

const headerStart = lineOf('<header class="page-head">')
const headerEnd = headerStart ? lineOf('</header>', headerStart) : null
const sections = tabSections()

console.log('管理操作入口的位置')
console.log('='.repeat(66))

if (!headerStart || !headerEnd) {
  console.log('  FAIL 找不到 <header class="page-head">')
  process.exit(1)
}
console.log(`  页头：第 ${headerStart}-${headerEnd} 行`)
for (const s of sections) {
  console.log(`  tab [${s.label}]：第 ${s.start}-${s.end} 行`)
}
console.log()

for (const action of PAGE_LEVEL_ACTIONS) {
  const occurrences = lines
    .map((line, index) => (line.includes(action.binding) ? index + 1 : null))
    .filter(Boolean)

  if (!occurrences.length) {
    problems.push(`${action.label}：找不到入口（${action.binding}）`)
    console.log(`  FAIL ${action.label}：页面上没有这个入口`)
    continue
  }

  // 重复也要报：只取第一处的话，「页头有一份 + 另一个 tab 还剩一份」照样通过 ——
  // 同一个操作两个按钮，改的时候很容易只改一处。
  if (occurrences.length > 1) {
    problems.push(`${action.label}：入口出现 ${occurrences.length} 次（第 ${occurrences.join('/')} 行）`)
    console.log(`  FAIL ${action.label}：入口重复，出现在第 ${occurrences.join('、')} 行`)
  }

  const at = occurrences[0]
  const inHeader = headerStart < at && at < headerEnd
  const inTab = sections.find((s) => s.end && s.start < at && at < s.end)

  if (!inHeader) {
    problems.push(`${action.label}：入口不在页头（第 ${at} 行）`)
    console.log(`  FAIL ${action.label}：入口在第 ${at} 行，不在页头里`)
  } else if (inTab) {
    problems.push(`${action.label}：入口落在 ${inTab.label} tab 内`)
    console.log(`  FAIL ${action.label}：入口落在 ${inTab.label} tab 的 section 内`)
  } else if (occurrences.length === 1) {
    console.log(`  OK   ${action.label}：在页头第 ${at} 行，对所有 tab 可见且只有一处`)
  }
}

console.log()
if (problems.length) {
  console.log(`  ${problems.length} 项不达标 —— 入口不在问题出现的地方，用户就找不到它`)
  process.exitCode = 1
} else {
  console.log('  全部达标：页面级管理操作都在页头')
}
