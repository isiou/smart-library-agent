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
        /* fall through */
      }
    }
    return md.utils.escapeHtml(code)
  },
})

// Valid URL-path characters per RFC 3986 (ASCII only — no CJK, no full-width).
// Terminates at whitespace, CJK chars, full-width punctuation, or CJK quotes.
const _URL_PATH = "[A-Za-z0-9\\-._~:/?#\\[\\]@!$&'()*+,;=%]+"
const _URL_RE = new RegExp(`https?://${_URL_PATH}`, 'g')

/**
 * Detect bare URLs in text and wrap them in angle brackets so markdown-it
 * renders them as clickable links. Only ASCII URL chars are captured —
 * CJK characters, full-width punctuation, and whitespace act as delimiters.
 */
function _autoLinkUrls(text) {
  return text.replace(_URL_RE, (url) => `<${url}>`)
}

/**
 * Render complete markdown text to HTML.
 */
export function renderMarkdown(text) {
  if (!text) return ''
  return md.render(_autoLinkUrls(text))
}

/**
 * Render streaming text with incomplete-block detection.
 * Handles unclosed code fences (```) by buffering the trailing incomplete block.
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
