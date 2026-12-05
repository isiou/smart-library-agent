/** 兴趣图谱与学习社群（Tier 1.2） */
import client from './client'

// Tier 1.2 兴趣图谱与学习社群

/** 获取MyMatches信息 */
export async function getMyMatches(limit = 5) {
  const { data } = await client.get('/community/me', { params: { limit } })
  return data
}

/** 列出Communities信息 */
export async function listCommunities() {
  const { data } = await client.get('/community/communities')
  return data
}

/** 获取Interest图谱信息 */
export async function getInterestGraph() {
  const { data } = await client.get('/community/graph')
  return data
}

/** recomputeCommunities信息 */
export async function recomputeCommunities() {
  const { data } = await client.post('/community/recompute')
  return data
}
