/** 对话正文的 Markdown 渲染：markdown-it 配置与流式未闭合块判定。 */
import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import c from 'highlight.js/lib/languages/c'
import cpp from 'highlight.js/lib/languages/cpp'
import css from 'highlight.js/lib/languages/css'
import go from 'highlight.js/lib/languages/go'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import markdown from 'highlight.js/lib/languages/markdown'
import python from 'highlight.js/lib/languages/python'
import rust from 'highlight.js/lib/languages/rust'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

// 只注册常用语言：完整包会把 2 MB 左右的全语言打进对话首屏 chunk。
const LANGUAGES = {
  bash,
  c,
  cpp,
  css,
  go,
  java,
  javascript,
  json,
  markdown,
  python,
  rust,
  sql,
  typescript,
  xml,
  yaml,
}
const ALIASES = {
  js: 'javascript',
  ts: 'typescript',
  py: 'python',
  sh: 'bash',
  shell: 'bash',
  yml: 'yaml',
  md: 'markdown',
  html: 'xml',
}
for (const [name, language] of Object.entries(LANGUAGES)) {
  hljs.registerLanguage(name, language)
}
for (const [alias, name] of Object.entries(ALIASES)) {
  hljs.registerLanguage(alias, LANGUAGES[name])
}

const md = new MarkdownIt({
  html: false,
  // 交给 markdown-it 自己的链接识别：它会跳过代码块、行内代码与链接目标，
  // 不会把 `**https://…**` 的强调符号吃进 href。
  linkify: true,
  breaks: true,
  typographer: true,
  highlight(code, lang) {
    if (lang && hljs.getLanguage(lang)) {
      try {
        return hljs.highlight(code, { language: lang }).value
      } catch {
        /* 高亮失败，退回下面的转义输出 */
      }
    }
    return md.utils.escapeHtml(code)
  },
})

// 模型回答里的外部链接不应把整个 SPA 导航走。
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  const href = tokens[idx].attrGet('href') || ''
  // 协议相对链接（//example.com）同样是站外地址，不能把 SPA 整页导航走。
  if (/^(?:https?:)?\/\//i.test(href)) {
    tokens[idx].attrSet('target', '_blank')
    tokens[idx].attrSet('rel', 'noopener noreferrer')
  }
  return self.renderToken(tokens, idx, options)
}

const WEB_IMAGE_RE = /^\/api\/v1\/chat\/web-images\/[a-f0-9]{64}$/

const defaultImage = md.renderer.rules.image
md.renderer.rules.image = (tokens, idx, options, env, self) => {
  const token = tokens[idx]
  const src = token.attrGet('src') || ''
  // 外部图片不直接进入正文：避免热链、跨站追踪与模型幻觉地址。
  // 网页图片只允许工具缓存后的同源地址；其余图片退化为 alt 文本。
  if (!WEB_IMAGE_RE.test(src)) {
    return md.utils.escapeHtml(token.content || token.attrGet('alt') || '')
  }
  token.attrSet('referrerpolicy', 'no-referrer')
  token.attrSet('loading', 'lazy')
  return defaultImage ? defaultImage(tokens, idx, options, env, self) : self.renderToken(tokens, idx, options)
}

/**
 * 引用角标：`[参考 N]` / `［参考 N］` / `【参考 N】` 渲染成 `#src-N` 上标。
 *
 * 在 token 层处理，不碰已渲染的 HTML：对 HTML 做正则会把链接 `title` 属性里的
 * 方括号也换掉，提前闭合属性并破坏 v-html 结构。链接形态 `[参考 3](URL)` 先由
 * markdown-it 解析成 link 节点，这里再整体替换，URL 里的括号也不会截断。
 * 代码块与行内代码没有 text token，因此保持不变。
 */
const CITATION_RE = /(?:\[|［|【)\s*参考\s*(\d+)\s*(?:\]|］|】)/g

md.core.ruler.push('citations', (state) => {
  if (!state.env?.citations) return
  // null 表示不限制（独立渲染/测试）；数字表示本轮 sources 的条数。
  // 没有来源（0）或编号越界时必须剥离标记，不能留下指向不存在来源的角标。
  const limit = state.env?.citationCount
  const withinLimit = (number) => {
    if (limit === null || limit === undefined) return true
    const value = Number(number)
    return Number.isInteger(value) && value >= 1 && value <= limit
  }
  for (const block of state.tokens) {
    if (block.type !== 'inline' || !block.children) continue
    const out = []
    const citation = (number) => {
      const token = new state.Token('citation', '', 0)
      token.content = number
      return token
    }
    const trimTrailingSpace = () => {
      const last = out[out.length - 1]
      if (last?.type === 'text') last.content = last.content.replace(/\s+$/, '')
    }
    const flushText = (text) => {
      let last = 0
      for (const match of text.matchAll(CITATION_RE)) {
        if (match.index > last) {
          const token = new state.Token('text', '', 0)
          token.content = text.slice(last, match.index)
          out.push(token)
        }
        if (withinLimit(match[1])) out.push(citation(match[1]))
        else trimTrailingSpace()
        last = match.index + match[0].length
      }
      if (last < text.length) {
        const token = new state.Token('text', '', 0)
        token.content = text.slice(last)
        out.push(token)
      }
    }
    for (let i = 0; i < block.children.length; i += 1) {
      const child = block.children[i]
      if (
        child.type === 'link_open' &&
        block.children[i + 1]?.type === 'text' &&
        block.children[i + 2]?.type === 'link_close'
      ) {
        const match = block.children[i + 1].content.trim().match(/^参考\s*(\d+)$/)
        if (match) {
          if (withinLimit(match[1])) out.push(citation(match[1]))
          else trimTrailingSpace()
          i += 2
          continue
        }
      }
      if (child.type === 'text') flushText(child.content)
      else out.push(child)
    }
    block.children = out
  }
})

md.renderer.rules.citation = (tokens, idx) => {
  const number = md.utils.escapeHtml(tokens[idx].content)
  return `<sup class="md-cite"><a href="#src-${number}">${number}</a></sup>`
}

/** 渲染完整 markdown 文本。 */
export function renderMarkdown(text, { citations = false, citationCount = null } = {}) {
  if (!text) return ''
  return md.render(text, { citations, citationCount })
}

/**
 * 把完整的 Markdown 拆成普通段落与 mermaid 图表块。
 *
 * 只识别已闭合的 ```mermaid 围栏；流式未闭合的围栏仍由 `renderStreaming`
 * 缓冲，不在这里渲染半张图。其他语言的代码块留在普通段落里。
 */
export function splitMermaidBlocks(text) {
  if (!text) return []
  const blocks = []
  const pattern = /(^|\n)```mermaid[^\n]*\n([\s\S]*?)\n```(?=\n|$)/g
  let cursor = 0
  for (const match of text.matchAll(pattern)) {
    const before = text.slice(cursor, match.index)
    if (before) blocks.push({ type: 'markdown', text: before })
    blocks.push({ type: 'mermaid', text: match[2] })
    cursor = match.index + match[0].length
  }
  if (cursor < text.length) blocks.push({ type: 'markdown', text: text.slice(cursor) })
  return blocks
}

/**
 * 渲染流式文本，并识别尚未闭合的块。
 * 未闭合的代码围栏（三个反引号）整块缓冲，不提前渲染。
 */
export function renderStreaming(text, { citations = false, citationCount = null } = {}) {
  if (!text) return { html: '', buffer: '' }

  const fenceMatches = text.match(/```/g)
  if (fenceMatches && fenceMatches.length % 2 === 1) {
    const lastFence = text.lastIndexOf('```')
    const safe = text.slice(0, lastFence)
    const buffer = text.slice(lastFence)
    return {
      html: safe ? md.render(safe, { citations, citationCount }) : '',
      buffer,
    }
  }

  return { html: md.render(text, { citations, citationCount }), buffer: '' }
}
