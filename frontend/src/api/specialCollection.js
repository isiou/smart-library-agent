/** 特藏数字人文前端 API：条目、三元组、图谱、策展与向量索引 */
import client from './client'

/** 列出Types信息 */
export async function listTypes() {
  const { data } = await client.get('/special-collections/types')
  return data
}

/** 检索条目信息 */
export async function searchItems(params = {}) {
  const { data } = await client.get('/special-collections/search', { params })
  return data
}

/** semantic检索信息 */
export async function semanticSearch(q, topK = 5) {
  const { data } = await client.get('/special-collections/semantic', {
    params: { q, top_k: topK },
  })
  return data
}

/** 获取条目信息 */
export async function getItem(id) {
  const { data } = await client.get(`/special-collections/${id}`)
  return data
}

/** 创建条目信息 */
export async function createItem(body) {
  const { data } = await client.post('/special-collections', body)
  return data
}

/** 更新条目信息 */
export async function updateItem(id, body) {
  const { data } = await client.put(`/special-collections/${id}`, body)
  return data
}

// 管理员归档 / 恢复一条特藏资料
/** 更新条目状态 */
export async function updateItemStatus(id, status, reason = '') {
  const { data } = await client.patch(`/special-collections/${id}/status`, { status, reason })
  return data
}

/** 删除条目信息 */
export async function deleteItem(id) {
  const { data } = await client.delete(`/special-collections/${id}`)
  return data
}

/** 获取图谱信息 */
export async function getGraph(params = {}) {
  const { data } = await client.get('/special-collections/graph', { params })
  return data
}

/** 获取EntitySuggestions信息 */
export async function getEntitySuggestions(q, limit = 10) {
  const { data } = await client.get('/special-collections/graph/entities', {
    params: { q, limit },
  })
  return data
}

// 实体别名管理（管理员）：「别名 → 规范名」的人工映射，规则可推导的简繁/敬称差异由后端读时对齐

/** 列出EntityAliases信息 */
export async function listEntityAliases(q = '') {
  const params = {}
  const keyword = String(q || '').trim()
  if (keyword) params.q = keyword
  const { data } = await client.get('/special-collections/graph/aliases', { params })
  return data
}

/** 创建EntityAlias信息 */
export async function createEntityAlias(body) {
  const { data } = await client.post('/special-collections/graph/aliases', body)
  return data
}

/** 删除EntityAlias信息 */
export async function deleteEntityAlias(aliasId) {
  const { data } = await client.delete(`/special-collections/graph/aliases/${aliasId}`)
  return data
}

/** 获取图谱Stats信息 */
export async function getGraphStats() {
  const { data } = await client.get('/special-collections/graph/stats')
  return data
}

/** 获取ScholarProfile信息 */
export async function getScholarProfile(id) {
  const { data } = await client.get(`/special-collections/${id}/profile`)
  return data
}

/** 获取条目Triples信息 */
export async function getItemTriples(id) {
  const { data } = await client.get(`/special-collections/${id}/triples`)
  return data
}

/** 提取条目信息 */
export async function extractItem(id) {
  const { data } = await client.post(`/special-collections/${id}/extract`, null)
  return data
}

/** rebuild图谱信息 */
export async function rebuildGraph(collectionType = '') {
  const { data } = await client.post('/special-collections/graph/rebuild', null, {
    params: collectionType ? { collection_type: collectionType } : {},
  })
  return data
}

// 为特藏建立向量索引
/** reindexSpecial信息 */
export async function reindexSpecial({ limit = null, force = false, includeArchived = false } = {}) {
  const params = {}
  if (limit) params.limit = limit
  if (force) params.force = true
  if (includeArchived) params.include_archived = true
  const { data } = await client.post('/special-collections/reindex', null, {
    params,
  })
  return data
}

/** 列出Exhibitions信息 */
export async function listExhibitions({ includeUnpublished = false, status = '' } = {}) {
  const params = {}
  if (includeUnpublished) params.include_unpublished = true
  if (status) params.status = status
  const { data } = await client.get('/special-collections/exhibitions', { params })
  return data
}

/** 获取Exhibition信息 */
export async function getExhibition(id) {
  const { data } = await client.get(`/special-collections/exhibitions/${id}`)
  return data
}

/** 创建Exhibition信息 */
export async function createExhibition(body) {
  const { data } = await client.post('/special-collections/exhibitions', body)
  return data
}

/** 更新Exhibition信息 */
export async function updateExhibition(id, body) {
  const { data } = await client.put(`/special-collections/exhibitions/${id}`, body)
  return data
}

/** 更新Exhibition状态 */
export async function updateExhibitionStatus(id, status) {
  const { data } = await client.patch(`/special-collections/exhibitions/${id}/status`, { status })
  return data
}

/** 删除Exhibition信息 */
export async function deleteExhibition(id) {
  const { data } = await client.delete(`/special-collections/exhibitions/${id}`)
  return data
}
