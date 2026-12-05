/** 空间使用分析前端 API：座位、研讨室、门禁与入馆的聚合快照 */
import client from './client'

// 空间使用分析（大赛四大维度之一） 所有端点都是历史快照的聚合结果，不是实时空位

/** 获取空间Overview信息 */
export async function getSpaceOverview() {
  const { data } = await client.get('/space/overview')
  return data
}

/** 获取空间Insights信息 */
export async function getSpaceInsights(params = {}) {
  // 默认读快照；重算走 refreshSpace()
  const { data } = await client.get('/space/insights', { params: { refresh: false, ...params } })
  return data
}

/** 刷新空间信息 */
export async function refreshSpace() {
  const { data } = await client.post('/space/refresh')
  return data
}

/** 获取SeatUsage信息 */
export async function getSeatUsage() {
  const { data } = await client.get('/space/seats')
  return data
}

/** 获取RoomUsage信息 */
export async function getRoomUsage() {
  const { data } = await client.get('/space/rooms')
  return data
}

/** 获取GateFlow信息 */
export async function getGateFlow(limit = 12) {
  const { data } = await client.get('/space/gate', { params: { department_limit: limit } })
  return data
}

/** 获取DepartmentVisits信息 */
export async function getDepartmentVisits(limit = 15) {
  const { data } = await client.get('/space/readers/top', { params: { limit } })
  return data
}

/** 获取空间Thresholds信息 */
export async function getSpaceThresholds() {
  const { data } = await client.get('/space/thresholds')
  return data
}
