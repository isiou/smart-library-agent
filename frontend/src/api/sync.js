/** 同步管理面板端点 */
import client from './client'

/** 获取同步Dashboard信息 */
export async function getSyncDashboard() {
  const { data } = await client.get('/admin/sync')
  return data
}

/** 更新同步Settings信息 */
export async function updateSyncSettings(tasks) {
  const { data } = await client.put('/admin/sync/settings', { tasks })
  return data
}

/** trigger同步信息 */
export async function triggerSync(task) {
  const { data } = await client.post(`/admin/sync/${task}/run`)
  return data
}
