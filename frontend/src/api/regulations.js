/**
 * 规章制度端点：检索、增删改与重新索引。
 *
 * 写入由后端 `require_admin` 把关；分类取值是 borrowing / conduct / service，
 * 文案见 `utils/displayLabels.js`。
 */
import client from './client'

// 全量重建逐条算嵌入，远超 30s 默认超时；客户端先断开会让用户误以为失败。
const LONG_REQUEST = { timeout: 0 }

export async function searchRegulations(params = {}) {
  // 主入口 `GET /regulations`；`/regulations/search` 是兼容别名，新调用方走主入口。
  const { data } = await client.get('/regulations', { params })
  return data
}

export async function getRegulation(id) {
  const { data } = await client.get(`/regulations/${id}`)
  return data
}

export async function createRegulation(body) {
  const { data } = await client.post('/regulations', body)
  return data
}

export async function updateRegulation(id, body) {
  const { data } = await client.put(`/regulations/${id}`, body)
  return data
}

export async function deleteRegulation(id) {
  const { data } = await client.delete(`/regulations/${id}`)
  return data
}

export async function reindexRegulation(id) {
  const { data } = await client.post(`/regulations/${id}/reindex`)
  return data
}

export async function reindexAllRegulations() {
  const { data } = await client.post('/regulations/reindex-all', null, LONG_REQUEST)
  return data
}
