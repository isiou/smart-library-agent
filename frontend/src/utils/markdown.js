/** 对话正文的 Markdown 渲染：markdown-it 配置、裸 URL 自动链接、流式未闭合块判定。 */
import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js'

const md = new MarkdownIt({
  html: false,
  linkify: false,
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

// RFC 3986 的合法 URL 字符（仅 ASCII，不含中文与全角）。
// 空格、中文字符、全角标点与中文引号都充当分隔符。
const _URL_PATH = "[A-Za-z0-9\\-._~:/?#\\[\\]@!$&'()*+,;=%]+"
const _URL_RE = new RegExp(`https?://${_URL_PATH}`, 'g')

// 结尾这些字符几乎总是句子标点，而不是 URL 的一部分。带上它们会生成
// "https://x/a."、"https://x/a)" 这类 404 的 href，并弄坏 markdown 链接目标。
const _TRAILING_JUNK = /[.,!?;:'")\]}>]+$/

// 已经位于 markdown 链接语法或行内代码里的 URL 一律不改写，链接目标尤其不能碰 ——
// 回归绊线：把方括号链接的目标改写成尖括号形式，会在输出里留下半个链接语法，href 被破坏。
const _SKIP_CONTEXT = /\]\([^)]*$|`[^`]*$/

/**
 * 把文本里的裸 URL 包进尖括号，让 markdown-it 渲染成可点击链接。
 * 只捕获 ASCII URL 字符，中文、全角标点与空格都充当分隔符。
 */
function _autoLinkUrls(text) {
  return text.replace(_URL_RE, (url, offset, whole) => {
    if (_SKIP_CONTEXT.test(whole.slice(0, offset))) return url
    const trimmed = url.replace(_TRAILING_JUNK, '')
    if (!trimmed) return url
    const trailing = url.slice(trimmed.length)
    // 结尾的 ')' 可能属于路径里成对的括号：URL 自身左括号多于右括号时才保留它。
    let keep = trimmed
    let rest = trailing
    if (rest.startsWith(')') && (keep.match(/\(/g) || []).length > (keep.match(/\)/g) || []).length) {
      keep += ')'
      rest = rest.slice(1)
    }
    return `<${keep}>${rest}`
  })
}

/** 渲染完整 markdown 文本。 */
export function renderMarkdown(text) {
  if (!text) return ''
  return md.render(_autoLinkUrls(text))
}

/**
 * 渲染流式文本，并识别尚未闭合的块。
 * 未闭合的代码围栏（三个反引号）整块缓冲，不提前渲染。
 */
export function renderStreaming(text) {
  if (!text) return { html: '', buffer: '' }

  const linked = _autoLinkUrls(text)

  const fenceMatches = linked.match(/```/g)
  if (fenceMatches && fenceMatches.length % 2 === 1) {
    const lastFence = linked.lastIndexOf('```')
    const safe = linked.slice(0, lastFence)
    const buffer = linked.slice(lastFence)
    return { html: safe ? md.render(safe) : '', buffer }
  }

  const html = md.render(linked)
  return { html, buffer: '' }
}
