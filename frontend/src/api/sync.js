/** 同步管理面板端点。 */
import client from './client'

export async function getSyncDashboard() {
  const { data } = await client.get('/admin/sync')
  return data
}

export async function updateSyncSettings(tasks) {
  const { data } = await client.put('/admin/sync/settings', { tasks })
  return data
}

export async function triggerSync(task) {
  const { data } = await client.post(`/admin/sync/${task}/run`)
  return data
}
