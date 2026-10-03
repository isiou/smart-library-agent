import client from './client'

// ---- Tier 2.7 馆藏管理智能体 ----

/**
 * 读取馆藏分析报告。
 *
 * 默认 **不** 触发重新分析：分析会写库，而且要在整张 books 表上做聚合。
 * 旧版默认 refresh:true，于是每次打开页面都会隐式跑一次全量分析并长时间持锁，
 * 把登录等无关请求也一起拖死（database is locked）。
 * 「重新分析」按钮走 refreshCollection()。
 */
export async function getCollectionReport(params = {}) {
  const { data } = await client.get('/insights/collection', {
    params: { refresh: false, ...params },
    timeout: 0,
  })
  return data
}

export async function refreshCollection(kind = '') {
  const { data } = await client.post('/insights/collection/refresh', null, {
    params: kind ? { kind } : {},
    timeout: 0,
  })
  return data
}

export async function getSummary() {
  const { data } = await client.get('/insights/collection/summary')
  return data
}

export async function getThresholds() {
  const { data } = await client.get('/insights/thresholds')
  return data
}

// ---- Tier 1.3 / 1.4 生命周期与人格 ----

export async function listPersonas() {
  const { data } = await client.get('/persona')
  return data
}

export async function getMyLifecycle() {
  const { data } = await client.get('/persona/lifecycle')
  return data
}

export async function listStages() {
  const { data } = await client.get('/persona/lifecycle/stages')
  return data
}
