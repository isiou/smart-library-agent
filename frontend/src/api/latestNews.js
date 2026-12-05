/** 最新消息端点（官网新闻 / 通知公告 / 讲座预告） */
import client from './client'

/**
 * 列出Latest资讯信息
 *
 * @returns 处理结果
 */
export async function listLatestNews({
  category = '',
  q = '',
  status = '',
  includeUnpublished = false,
  page = 1,
  size = 20,
} = {}) {
  const { data } = await client.get('/latest-news', {
    params: { category, q, status, include_unpublished: includeUnpublished, page, size },
  })
  return data
}

/** 获取Latest资讯信息 */
export async function getLatestNews(id) {
  const { data } = await client.get(`/latest-news/${id}`)
  return data
}

/** 获取Latest资讯状态 */
export async function getLatestNewsStatus() {
  const { data } = await client.get('/latest-news/admin/status')
  return data
}

// 手动同步是后台任务：端点立即返回 202 回执 `{ task_id, status: 'pending', location }`，抓取与 AI 审核结果按 `task_id` 轮询 `GET /admin/tasks/{task_id}`（由 useBackgroundTask 承担）
/** 同步Latest资讯信息 */
export async function syncLatestNews() {
  const { data } = await client.post('/latest-news/sync')
  return data
}

/** 更新Latest资讯信息 */
export async function updateLatestNews(id, payload) {
  const { data } = await client.put(`/latest-news/${id}`, payload)
  return data
}
