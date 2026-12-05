// 校验页面级管理操作入口位于页头且唯一

import fs from 'node:fs'

const FILE = 'src/views/SpecialCollectionView.vue'

// 页面级管理操作入口置于页头
const PAGE_LEVEL_ACTIONS = [{ binding: '@click="reindexAll"', label: '建立向量索引' }]

const src = fs.readFileSync(FILE, 'utf-8')
// 清除注释后定位入口
const lines = src
  .replace(/<!-- [\s\S]*? -->/g, (comment) => comment.replace(/[^\n]/g, ' '))
  .replace(/^\s*\/\/.*$/gm, '')
  .split('\n')

const problems = []

/** line信息 */
function lineOf(needle, from = 1) {
  for (let i = from - 1; i < lines.length; i += 1) {
    if (lines[i].includes(needle)) return i + 1
  }
  return null
}

// 定位各 tab 的 section 行号区间
/**
 * 标签页Sections信息
 *
 * @returns 处理结果
 */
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

  // 校验管理操作入口不重复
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
