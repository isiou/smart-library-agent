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

// Trailing characters that are almost always sentence punctuation rather than
// part of the URL. Including them produced hrefs like "https://x/a." and
// "https://x/a)" which 404, and mangled markdown link targets.
const _TRAILING_JUNK = /[.,!?;:'")\]}>]+$/

// Never rewrite URLs that are already inside markdown link syntax or code, and
// never touch markdown link targets — rewriting `[t](url)` into `[t](<url>)`
// used to leave the literal `[t](` in the output and corrupt the href.
const _SKIP_CONTEXT = /\]\([^)]*$|`[^`]*$/

/**
 * Detect bare URLs in text and wrap them in angle brackets so markdown-it
 * renders them as clickable links. Only ASCII URL chars are captured —
 * CJK characters, full-width punctuation, and whitespace act as delimiters.
 */
function _autoLinkUrls(text) {
  return text.replace(_URL_RE, (url, offset, whole) => {
    if (_SKIP_CONTEXT.test(whole.slice(0, offset))) return url
    const trimmed = url.replace(_TRAILING_JUNK, '')
    if (!trimmed) return url
    const trailing = url.slice(trimmed.length)
    // A URL ending in ')' may legitimately close a parenthesised path; keep the
    // ')' when the URL itself has an unmatched '('.
    let keep = trimmed
    let rest = trailing
    if (rest.startsWith(')') && (keep.match(/\(/g) || []).length > (keep.match(/\)/g) || []).length) {
      keep += ')'
      rest = rest.slice(1)
    }
    return `<${keep}>${rest}`
  })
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
