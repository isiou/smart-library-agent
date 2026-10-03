import client from './client'

// ---- Tier 2.5 特藏数字人文 ----
// AI 策展与知识抽取会同步调用大模型，远超默认 30s，因此单列长超时。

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

export async function deleteItem(id) {
  const { data } = await client.delete(`/special-collections/${id}`)
  return data
}

export async function importSpecial(body) {
  const { data } = await client.post('/special-collections/import', body, LONG_REQUEST)
  return data
}

export async function getGraph(params = {}) {
  const { data } = await client.get('/special-collections/graph', { params })
  return data
}

export async function getGraphStats() {
  const { data } = await client.get('/special-collections/graph/stats')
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

export async function listExhibitions() {
  const { data } = await client.get('/special-collections/exhibitions')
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
