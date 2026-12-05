// 对话 Markdown 的 Mermaid 分块：只拆分已闭合的 mermaid 围栏，其他代码块保持原样
import { renderMarkdown, splitMermaidBlocks } from '../src/utils/markdown.js'

const failures = []

/** 检查信息 */
function check(name, actual, expected) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    failures.push(`${name}: 期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}`)
  }
}

check('普通文本', splitMermaidBlocks('普通回答'), [{ type: 'markdown', text: '普通回答' }])

check('前后文本与图表', splitMermaidBlocks('前文\n```mermaid\ngraph TD\n  A-->B\n```\n后文'), [
  { type: 'markdown', text: '前文' },
  { type: 'mermaid', text: 'graph TD\n  A-->B' },
  { type: 'markdown', text: '\n后文' },
])

check('其他语言代码块不拆分', splitMermaidBlocks('```js\nconsole.log(1)\n```'), [
  { type: 'markdown', text: '```js\nconsole.log(1)\n```' },
])

check('未闭合 mermaid 不拆分', splitMermaidBlocks('```mermaid\ngraph TD\n  A-->B'), [
  { type: 'markdown', text: '```mermaid\ngraph TD\n  A-->B' },
])

if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}

const internalImage = renderMarkdown(`![图](/api/v1/chat/web-images/${'a'.repeat(64)})`)
const externalImage = renderMarkdown('![外链图](https://example.com/a.png)')
if (!internalImage.includes('<img') || externalImage.includes('<img')) {
  failures.push('网页图片只能渲染同源缓存地址，外部图片必须退化为文本')
}
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
console.log('[OK] Mermaid 分块（普通 / 前后文本 / 其他代码块 / 未闭合围栏）')
console.log('[OK] Markdown 图片（同源缓存可渲染 / 外部地址降级）')
