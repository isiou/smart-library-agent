/**
 * 兴趣图谱与学习社群（Tier 1.2）。
 *
 * 数据全部来自库里已有的东西（偏好标签、借阅类目、历史检索词），
 * 用现成的 bge-m3 向量化后做余弦相似度，没有新增模型或向量库。
 */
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
