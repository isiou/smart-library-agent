import client from './client'

export async function searchRegulations(params = {}) {
  const { data } = await client.get('/regulations/search', { params })
  return data
}

export async function getRegulation(id) {
  const { data } = await client.get(`/regulations/${id}`)
  return data
}
