// 校验 GraphCanvas.vue 里所有 Cytoscape 选择器是否合法。
//
// 为什么需要：**不合法的选择器不会报错，而是匹配所有元素。**
// 实测踩到过 —— `node[showLabel = false]` 是非法写法（布尔值要用 `[?attr]` / `[!attr]`），
// 它被当成「匹配全部」，于是 `label: ''` 作用到了每个节点上，
// **整个图谱一个标签都不显示**，而构建、测试、控制台全都没有任何提示。
import cytoscape from 'cytoscape'

// 从组件源码里把选择器抠出来，避免在这里复制一份（复制会漂移）
import fs from 'node:fs'

const src = fs.readFileSync('src/components/special/GraphCanvas.vue', 'utf-8')
const selectors = [...src.matchAll(/selector:\s*'([^']+)'/g)].map((m) => m[1])

console.log(`从 GraphCanvas.vue 读到 ${selectors.length} 个选择器`)
console.log()

const cy = cytoscape({
  headless: true,
  elements: [
    { group: 'nodes', data: { id: 'a', showLabel: true } },
    { group: 'nodes', data: { id: 'b', showLabel: false } },
    { group: 'edges', data: { id: 'e1', source: 'a', target: 'b' } },
  ],
})

let bad = 0
for (const selector of selectors) {
  // **必须同时拦 console.warn 和 console.error。**
  //
  // 第一版只拦了 console.error，结果报告「全部合法」，而 stderr 上明明白白写着
  // `The selector '...' is invalid` —— Cytoscape 走的是另一条通道。
  // 一个抓不到问题的检查比没有检查更糟，因为它让人以为这道防线有人守。
  const messages = []
  const origError = console.error
  const origWarn = console.warn
  console.error = (...args) => messages.push(args.map(String).join(' '))
  console.warn = (...args) => messages.push(args.map(String).join(' '))
  let count = 0
  try {
    count = cy.elements(selector).length
  } catch (e) {
    messages.push(e.message)
  } finally {
    console.error = origError
    console.warn = origWarn
  }

  if (messages.length) {
    bad += 1
    console.log(`  FAIL ${selector}`)
    for (const m of messages) console.log(`       ${m.trim()}`)
  } else {
    console.log(`  OK   ${selector.padEnd(42)} 匹配 ${count} 个元素`)
  }
}

console.log()
if (bad) {
  console.log(`  ${bad} 个选择器非法 —— 非法的选择器会匹配全部元素，样式会作用到所有节点上`)
  process.exitCode = 1
} else {
  console.log('  全部合法')
}

// ---- 语义断言：标签抑制规则必须只命中该命中的那些 ----
//
// 语法合法还不够。`node[showLabel = false]` 的问题是它匹配了**所有**节点，
// 于是 `label: ''` 把整个图谱的标签都清掉了。所以还要断言：
// 带 showLabel 的选择器必须把 true / false 两类分开。
const labelSelectors = selectors.filter((s) => s.includes('showLabel'))
console.log()
console.log('=== 标签抑制规则的语义 ===')
if (!labelSelectors.length) {
  console.log('  （没有找到带 showLabel 的选择器，跳过）')
} else {
  for (const selector of labelSelectors) {
    const matched = cy
      .elements(selector)
      .map((el) => el.id())
      .sort()
    const shouldBe = selector.includes('!') ? ['b'] : ['a']
    const okSemantics = matched.length === 1 && matched[0] === shouldBe[0]
    console.log(
      `  ${okSemantics ? 'OK  ' : 'FAIL'} ${selector.padEnd(24)} 选中 [${matched.join(', ')}]` +
        `（应只选中 [${shouldBe.join(', ')}]）`,
    )
    if (!okSemantics) {
      console.log('       匹配错的话，要么所有标签都被清掉，要么该藏的没藏')
      process.exitCode = 1
    }
  }
}

process.exit(process.exitCode ?? 0)
