/** 站内回跳路径：只接受以单个 `/` 开头的地址，拒绝协议相对与反斜杠绕过。 */
export function safeInternalPath(value) {
  const text = String(value || '').trim()
  if (!text.startsWith('/') || text.startsWith('//') || text.includes('\\')) return ''
  return text
}

/** 外部链接白名单：只允许 http(s)，避免数据里的 `javascript:` 被直接绑到 href。 */
export function safeExternalUrl(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  try {
    const url = new URL(text)
    return url.protocol === 'http:' || url.protocol === 'https:' ? text : ''
  } catch {
    return ''
  }
}
