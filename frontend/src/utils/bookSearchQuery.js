/**
 * 馆藏检索页的「URL 查询参数 ⇄ 页面状态」映射（纯函数）。
 *
 * 抽出来的理由有两个：
 *
 * 1. **搜索首页与结果层是靠 URL 区分的**，这段判断决定了「进页面要不要查数据」。
 *    放在组件里只能靠肉眼看，抽成纯函数就能直接测 —— 而它一旦错了，
 *    症状是首页悄悄查了一屏数据（用户会把它当成全部馆藏），并不报错。
 * 2. 组件里不需要再各写一遍清理参数、剔除空值的逻辑。
 */

/** URL 查询参数 → 组件状态。缺省与非法值都收敛到「未搜索」那一侧。 */
export function readSearchQuery(query) {
  const page = Number(query?.page)
  return {
    q: String(query?.q || ''),
    category: String(query?.category || ''),
    page: Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1,
  }
}

/**
 * 是否已经搜过 = URL 里有没有查询参数。
 *
 * 用 URL 而不是本地布尔值：刷新、分享链接、浏览器前进后退都能回到同一状态，
 * 「返回」也就是真的退回上一层。
 */
export function hasSearchQuery(query) {
  return Object.keys(query || {}).length > 0
}

/**
 * 组件状态 → 新的 URL 查询参数（`router.push({ query })` 的入参）。
 *
 * `browse` 表示「这是一次主动检索」：无关键词、无分类时也要留一个 `page`，
 * 否则 URL 和搜索首页完全一样，页面会停在首页 —— 用户点了「搜索」却什么都没发生。
 */
export function buildSearchQuery({ q, category, page, browse = false } = {}) {
  const cleaned = {}
  const text = String(q || '').trim()
  if (text) cleaned.q = text
  if (category) cleaned.category = category
  if (page && page > 1) cleaned.page = String(page)
  if (!Object.keys(cleaned).length && browse) cleaned.page = '1'
  return cleaned
}
