/**
 * 附件的图标、类型标签与体积文案。
 *
 * 类型优先读后端返回的 `kind` / `mime`；旧消息只有文件名，才退回扩展名推导。
 * 输入区与消息气泡共用这一份，避免两个地方对同一个文件给出不同说法。
 */
const WORD_EXTS = ['doc', 'docx']
const TEXT_EXTS = ['txt', 'md', 'markdown', 'csv', 'json', 'log', 'yaml', 'yml']
const IMAGE_EXTS = ['jpg', 'jpeg', 'png', 'gif', 'webp']

function extensionOf(name) {
  return String(name || '')
    .split('.')
    .pop()
    ?.toLowerCase()
}

/** 附件类型：图片 / PDF 文档 / 文档 / 文本文件 / 文件。 */
export function attachmentTypeLabel(item) {
  if (item?.kind === 'image' || String(item?.mime || '').startsWith('image/')) return '图片'
  if (item?.mime === 'application/pdf') return 'PDF 文档'
  if (item?.kind === 'document') return '文档'
  if (item?.kind === 'text') return '文本文件'
  const ext = extensionOf(item?.name)
  if (WORD_EXTS.includes(ext)) return '文档'
  if (ext === 'pdf') return 'PDF 文档'
  if (TEXT_EXTS.includes(ext)) return '文本文件'
  if (IMAGE_EXTS.includes(ext)) return '图片'
  return '文件'
}

/** 附件图标：图片用 image，其余用 file-text。 */
export function attachmentIconName(item) {
  return attachmentTypeLabel(item) === '图片' ? 'image' : 'file-text'
}

/** 图标色调，和卡片类型标签保持一致。 */
export function attachmentTone(item) {
  const label = attachmentTypeLabel(item)
  if (label === '图片') return 'image'
  if (label === 'PDF 文档') return 'pdf'
  if (label === '文档') return 'word'
  if (label === '文本文件') return 'text'
  return 'file'
}

/** 附件体积：小于 1 MB 用 KB，否则一位小数的 MB。 */
export function attachmentSizeLabel(size) {
  const bytes = Number(size)
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** 输入区附件的副标题：图片说体积，文档说抽取字数。 */
export function attachmentMetaLabel(item) {
  if (item?.kind === 'image') return attachmentSizeLabel(item.size) || '图片'
  if (item?.chars) return `${item.chars} 字`
  return attachmentSizeLabel(item.size)
}
