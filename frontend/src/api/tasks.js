/** 后台任务状态查询 */
import client from './client'

/** 获取Task信息 */
export async function getTask(taskId) {
  const { data } = await client.get(`/admin/tasks/${encodeURIComponent(taskId)}`)
  return data
}
