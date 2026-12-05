/** 馆藏检索页的「URL 查询参数 ⇄ 页面状态」映射（纯函数） */

/** URL 查询参数 → 组件状态 */
export function readSearchQuery(query) {
  const page = Number(query?.page)
  return {
    q: String(query?.q || ''),
    field: String(query?.field || 'any'),
    category: String(query?.category || ''),
    page: Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1,
  }
}

/** 是否已经搜过 = URL 里有没有检索字段（关键词 / 分类 / 页码） */
export function hasSearchQuery(query) {
  return Boolean(query?.q || query?.category || query?.page)
}

/** 组件状态 → 新的 URL 查询参数（`router.push({ query })` 的入参） */
export function buildSearchQuery({ q, field, category, page, browse = false } = {}) {
  const cleaned = {}
  const text = String(q || '').trim()
  if (text) cleaned.q = text
  if (field && field !== 'any') cleaned.field = field
  if (category) cleaned.category = category
  if (page && page > 1) cleaned.page = String(page)
  if (!Object.keys(cleaned).length && browse) cleaned.page = '1'
  return cleaned
}
