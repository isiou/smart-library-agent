/**
 * 图书检索端点（馆藏目录）。
 *
 * 分类取值来自后端 `GET /books/categories`（真实馆藏是中图法类目），
 * 前端不要硬编码分类列表。
 */
import client from './client'

export async function searchBooks(params = {}) {
  // 主入口 `GET /books`（关键词与浏览同一端点）；`/books/search` 是兼容别名，
  // docstring 已承诺新调用方走主入口，未来别名下线前这里必须迁走。
  const { data } = await client.get('/books', { params })
  return data
}

export async function listCategories() {
  const { data } = await client.get('/books/categories')
  return data
}

/** 全馆册数与已分类册数（分类求和会漏掉未分类的馆藏）。 */
export async function getBookStats() {
  const { data } = await client.get('/books/stats')
  return data
}

/** 单册详情：含架位（`location` / `shelf_address`）与索书号、记录号。 */
export async function getBook(id) {
  const { data } = await client.get(`/books/${id}`)
  return data
}
