/**
 * 在线 OPAC 目录端点。
 *
 * 只有在 `/catalog/config` 返回 online 时才会被检索页调用；本地模式继续使用
 * `api/books.js`，避免把两套数据源混在同一个响应契约里。
 */
import client from './client'

export async function getCatalogConfig() {
  const { data } = await client.get('/catalog/config')
  return data
}

export async function searchCatalog(params = {}) {
  // 主入口 `GET /catalog`；`/catalog/search` 是兼容别名，新调用方走主入口。
  const { data } = await client.get('/catalog', { params })
  return data
}

/** 单条在线书目详情；`marcNo` 为 OPAC 书目记录号（字符串，保留前导零）。 */
export async function getCatalogBook(marcNo) {
  const { data } = await client.get(`/catalog/books/${encodeURIComponent(marcNo)}`)
  return data
}

/** 在线馆藏复本；用于对话书目卡片展示“是否有馆藏”。 */
export async function getCatalogHoldings(marcNo) {
  const { data } = await client.get(`/catalog/books/${encodeURIComponent(marcNo)}/holdings`)
  return data
}

/** 热门榜与馆员推荐快照；db / online 两种图书数据源下都可读取。 */
export async function getHighlights(params = {}) {
  const { data } = await client.get('/catalog/highlights', { params })
  return data
}
