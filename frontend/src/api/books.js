/**
 * 图书检索端点（馆藏目录）。
 *
 * 分类取值来自后端 `GET /books/categories`（真实馆藏是中图法类目），
 * 前端不要硬编码分类列表。
 */
import client from './client'

export async function searchBooks(params = {}) {
  const { data } = await client.get('/books/search', { params })
  return data
}

export async function listCategories() {
  const { data } = await client.get('/books/categories')
  return data
}

export async function getBookLocation(id) {
  const { data } = await client.get(`/books/${id}/location`)
  return data
}
