/** 规章制度端点：检索、增删改与重新索引 */
import client from './client'

// 全量重建逐条算嵌入，远超 30s 默认超时；客户端先断开会让用户误以为失败
const LONG_REQUEST = { timeout: 0 }

/** 检索Regulations信息 */
export async function searchRegulations(params = {}) {
  // 主入口 `GET /regulations`；`/regulations/search` 是兼容别名，新调用方走主入口
  const { data } = await client.get('/regulations', { params })
  return data
}

/** 获取Regulation信息 */
export async function getRegulation(id) {
  const { data } = await client.get(`/regulations/${id}`)
  return data
}

/** 创建Regulation信息 */
export async function createRegulation(body) {
  const { data } = await client.post('/regulations', body)
  return data
}

/** 更新Regulation信息 */
export async function updateRegulation(id, body) {
  const { data } = await client.put(`/regulations/${id}`, body)
  return data
}

/** 删除Regulation信息 */
export async function deleteRegulation(id) {
  const { data } = await client.delete(`/regulations/${id}`)
  return data
}

/** reindexRegulation信息 */
export async function reindexRegulation(id) {
  const { data } = await client.post(`/regulations/${id}/reindex`)
  return data
}

/** reindexRegulations信息 */
export async function reindexAllRegulations() {
  const { data } = await client.post('/regulations/reindex-all', null, LONG_REQUEST)
  return data
}
