import client from './client'

// ---- Tier 1.2 兴趣图谱与学习社群 ----

export async function getMyMatches(limit = 5) {
  const { data } = await client.get('/community/me', { params: { limit } })
  return data
}

export async function listCommunities() {
  const { data } = await client.get('/community/communities')
  return data
}

export async function getInterestGraph() {
  const { data } = await client.get('/community/graph')
  return data
}

export async function recomputeCommunities() {
  const { data } = await client.post('/community/recompute')
  return data
}

export async function listReaders() {
  const { data } = await client.get('/community/readers')
  return data
}
