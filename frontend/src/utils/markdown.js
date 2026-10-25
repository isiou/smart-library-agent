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

// 模型回答里的外部链接不应把整个 SPA 导航走；引用角标由 MarkdownContent 单独处理。
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  const href = tokens[idx].attrGet('href') || ''
  if (/^https?:\/\//i.test(href)) {
    tokens[idx].attrSet('target', '_blank')
    tokens[idx].attrSet('rel', 'noopener noreferrer')
  }
  return self.renderToken(tokens, idx, options)
}

/** 渲染完整 markdown 文本。 */
export function renderMarkdown(text) {
  if (!text) return ''
  return md.render(text)
}

/**
 * 渲染流式文本，并识别尚未闭合的块。
 * 未闭合的代码围栏（三个反引号）整块缓冲，不提前渲染。
 */
export function renderStreaming(text) {
  if (!text) return { html: '', buffer: '' }

  const fenceMatches = text.match(/```/g)
  if (fenceMatches && fenceMatches.length % 2 === 1) {
    const lastFence = text.lastIndexOf('```')
    const safe = text.slice(0, lastFence)
    const buffer = text.slice(lastFence)
    return { html: safe ? md.render(safe) : '', buffer }
  }

  return { html: md.render(text), buffer: '' }
}
