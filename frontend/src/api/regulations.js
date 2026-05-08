import client from './client'

export async function searchRegulations(params = {}) {
  const { data } = await client.get('/regulations/search', { params })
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
  const { data } = await client.post('/regulations/reindex-all')
  return data
}
