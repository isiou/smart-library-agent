import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js'

const md = new MarkdownIt({
  html: false,
  linkify: true,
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
    return ''
  },
})

/**
 * Render complete markdown text to HTML.
 */
export function renderMarkdown(text) {
  if (!text) return ''
  return md.render(text)
}

/**
 * Render streaming text with incomplete-block detection.
 * Handles unclosed code fences (```) by buffering the trailing incomplete block.
 */
export function renderStreaming(text) {
  if (!text) return { html: '', buffer: '' }

  // Detect unclosed fenced code block
  const fenceMatches = text.match(/```/g)
  if (fenceMatches && fenceMatches.length % 2 === 1) {
    const lastFence = text.lastIndexOf('```')
    const safe = text.slice(0, lastFence)
    const buffer = text.slice(lastFence)
    return { html: safe ? md.render(safe) : '', buffer }
  }

  const html = md.render(text)
  return { html, buffer: '' }
}
