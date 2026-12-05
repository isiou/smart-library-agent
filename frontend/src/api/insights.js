/** 馆藏分析（Tier 2.7）与馆员人格 / 生命周期（Tier 1.3、1.4）端点 */
import client from './client'

// Tier 2.7 馆藏分析

// 读取馆藏分析报告
/** 获取CollectionReport信息 */
export async function getCollectionReport(params = {}) {
  const { data } = await client.get('/insights/collection', {
    params: { refresh: false, ...params },
  })
  return data
}

/** 刷新Collection信息 */
export async function refreshCollection(kind = '') {
  const { data } = await client.post('/insights/collection/refresh', null, {
    params: kind ? { kind } : {},
    timeout: 0,
  })
  return data
}

/** 获取Thresholds信息 */
export async function getThresholds() {
  const { data } = await client.get('/insights/thresholds')
  return data
}

// 馆藏与流通总量：只读标量聚合，用于分析页概览
/** 获取CollectionOverview信息 */
export async function getCollectionOverview() {
  const { data } = await client.get('/insights/collection/overview')
  return data
}

// Tier 1.3 / 1.4 生命周期与人格

/** 列出Personas信息 */
export async function listPersonas() {
  const { data } = await client.get('/persona')
  return data
}

/** 获取MyLifecycle信息 */
export async function getMyLifecycle() {
  const { data } = await client.get('/persona/lifecycle')
  return data
}
