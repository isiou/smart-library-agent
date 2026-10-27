/**
 * 馆藏分析（Tier 2.7）与馆员人格 / 生命周期（Tier 1.3、1.4）端点。
 *
 * 聚合分析在整张 books 表上做，且会写库，所以读缓存与重算是两个函数：
 * 页面加载只读快照，重算必须由按钮显式触发。端点背后是 `insights.py`、
 * `persona.py`。
 */
import client from './client'

// Tier 2.7 馆藏分析

/**
 * 读取馆藏分析报告。
 *
 * 默认不触发重算：一次全量分析要写库，并在 books 表上做聚合；长时间持锁会把
 * 登录等无关请求一起拖死（database is locked）。不能因为「打开了页面」就隐式执行。
 * 回归绊线：默认 `refresh:true` 会让每次打开页面都跑一次全量分析。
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

export async function getThresholds() {
  const { data } = await client.get('/insights/thresholds')
  return data
}

/** 馆藏与流通总量：只读标量聚合，用于分析页概览。 */
export async function getCollectionOverview() {
  const { data } = await client.get('/insights/collection/overview')
  return data
}

// Tier 1.3 / 1.4 生命周期与人格

export async function listPersonas() {
  const { data } = await client.get('/persona')
  return data
}

export async function getMyLifecycle() {
  const { data } = await client.get('/persona/lifecycle')
  return data
}
