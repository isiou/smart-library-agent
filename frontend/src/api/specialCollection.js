/** 特藏数字人文前端 API：条目、三元组、图谱、策展与向量索引。 */
import client from './client'

// Tier 2.5 特藏数字人文
// AI 策展与知识抽取会同步调用大模型，远超默认 30s，因此单列长超时。
//
// 注意：`POST /special-collections/import`（从公众号导入特藏）在后端存在，
// 但前端从没有过调用点 —— 空状态文案里的「导入」从来没有对应按钮。
// 该绑定自加入起就没人调用，已删除；要恢复功能得连界面入口一起做。

const LONG_REQUEST = { timeout: 0 }

export async function listTypes() {
  const { data } = await client.get('/special-collections/types')
  return data
}

export async function searchItems(params = {}) {
  const { data } = await client.get('/special-collections/search', { params })
  return data
}

export async function semanticSearch(q, topK = 5) {
  const { data } = await client.get('/special-collections/semantic', {
    params: { q, top_k: topK },
  })
  return data
}

export async function getItem(id) {
  const { data } = await client.get(`/special-collections/${id}`)
  return data
}

export async function createItem(body) {
  const { data } = await client.post('/special-collections', body)
  return data
}

export async function updateItem(id, body) {
  const { data } = await client.put(`/special-collections/${id}`, body)
  return data
}

/** 管理员归档 / 恢复一条特藏资料。 */
export async function updateItemStatus(id, status, reason = '') {
  const { data } = await client.patch(`/special-collections/${id}/status`, { status, reason })
  return data
}

export async function deleteItem(id) {
  const { data } = await client.delete(`/special-collections/${id}`)
  return data
}

export async function getGraph(params = {}) {
  const { data } = await client.get('/special-collections/graph', { params })
  return data
}

export async function getEntitySuggestions(q, limit = 10) {
  const { data } = await client.get('/special-collections/graph/entities', {
    params: { q, limit },
  })
  return data
}

// ---- 实体别名管理（管理员）----
// 「别名 → 规范名」的人工映射；规则能推导的简繁/敬称差异由后端读时对齐处理，
// 不需要登记。登记重复别名返回 409，别名与规范名归一化后相同或成环返回 422。

export async function listEntityAliases(q = '') {
  const params = {}
  const keyword = String(q || '').trim()
  if (keyword) params.q = keyword
  const { data } = await client.get('/special-collections/graph/aliases', { params })
  return data
}

export async function createEntityAlias(body) {
  const { data } = await client.post('/special-collections/graph/aliases', body)
  return data
}

export async function deleteEntityAlias(aliasId) {
  const { data } = await client.delete(`/special-collections/graph/aliases/${aliasId}`)
  return data
}

export async function getGraphStats() {
  const { data } = await client.get('/special-collections/graph/stats')
  return data
}

export async function getScholarProfile(id) {
  const { data } = await client.get(`/special-collections/${id}/profile`)
  return data
}

export async function getItemTriples(id) {
  const { data } = await client.get(`/special-collections/${id}/triples`)
  return data
}

export async function extractItem(id) {
  const { data } = await client.post(`/special-collections/${id}/extract`, null, LONG_REQUEST)
  return data
}

export async function rebuildGraph(collectionType = '') {
  const { data } = await client.post('/special-collections/graph/rebuild', null, {
    ...LONG_REQUEST,
    params: collectionType ? { collection_type: collectionType } : {},
  })
  return data
}

/**
 * 为特藏建立向量索引。
 *
 * 导入只写 SQLite 行、`is_vectorized` 保持 False —— 索引不会自动建立。
 * 默认只重建公开可见的活跃条目，归档向量保持原样；显式 include_archived
 * 才处理归档。嵌入失败不会删掉已有向量（`replace_entry_vectors` 先算后删）。
 */
export async function reindexSpecial({ limit = null, force = false, includeArchived = false } = {}) {
  const params = {}
  if (limit) params.limit = limit
  if (force) params.force = true
  if (includeArchived) params.include_archived = true
  const { data } = await client.post('/special-collections/reindex', null, {
    ...LONG_REQUEST,
    params,
  })
  return data
}

export async function listExhibitions({ includeUnpublished = false, status = '' } = {}) {
  const params = {}
  if (includeUnpublished) params.include_unpublished = true
  if (status) params.status = status
  const { data } = await client.get('/special-collections/exhibitions', { params })
  return data
}

export async function getExhibition(id) {
  const { data } = await client.get(`/special-collections/exhibitions/${id}`)
  return data
}

export async function createExhibition(body) {
  const { data } = await client.post('/special-collections/exhibitions', body, LONG_REQUEST)
  return data
}

export async function updateExhibition(id, body) {
  const { data } = await client.put(`/special-collections/exhibitions/${id}`, body)
  return data
}

export async function updateExhibitionStatus(id, status) {
  const { data } = await client.patch(`/special-collections/exhibitions/${id}/status`, { status })
  return data
}

export async function deleteExhibition(id) {
  const { data } = await client.delete(`/special-collections/exhibitions/${id}`)
  return data
}
