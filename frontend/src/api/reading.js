/** 官网阅读活动档案端点 */
import client from './client'

/** 列出阅读Activities信息 */
export async function listReadingActivities({ project = '', q = '', page = 1, size = 20 } = {}) {
  const { data } = await client.get('/reading-activities', {
    params: { project, q, page, size },
  })
  return data
}
