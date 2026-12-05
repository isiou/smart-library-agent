/** 图书检索端点（馆藏目录） */
import client from './client'

/** 检索图书信息 */
export async function searchBooks(params = {}) {
  // 主入口 `GET /books`（关键词与浏览共用）；`/books/search` 仅作兼容别名
  const { data } = await client.get('/books', { params })
  return data
}

/** 列出Categories信息 */
export async function listCategories() {
  const { data } = await client.get('/books/categories')
  return data
}

// 全馆册数与已分类册数（分类求和会漏掉未分类的馆藏）
/** 获取图书Stats信息 */
export async function getBookStats() {
  const { data } = await client.get('/books/stats')
  return data
}

// 单册详情：含架位（`location` / `shelf_address`）与索书号、记录号
/** 获取图书信息 */
export async function getBook(id) {
  const { data } = await client.get(`/books/${id}`)
  return data
}
