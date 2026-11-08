/**
 * 最新消息端点（官网新闻 / 通知公告 / 讲座预告）。
 *
 * 新抓取的消息先为 `pending`，只有已发布的才会出现在公开列表里；对非管理员
 * `include_unpublished` 不生效（后端会忽略），所以按角色传参是安全的。
 * 单条详情对非管理员表现为 404 —— 不是 403，403 会泄露「这条存在」。
 */
import client from './client'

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

export async function getLatestNews(id) {
  const { data } = await client.get(`/latest-news/${id}`)
  return data
}

export async function getLatestNewsStatus() {
  const { data } = await client.get('/latest-news/admin/status')
  return data
}

/**
 * 手动同步已改为后台任务：端点立即返回 202 回执
 * `{ task_id, status: 'pending', location }`，真正的抓取与 AI 审核结果按
 * `task_id` 轮询 `GET /admin/tasks/{task_id}`（由 useBackgroundTask 承担）。
 * 受理请求本身毫秒级返回，不再需要 `timeout: 0` 的长挂等待。
 *
 * 409 有两种形态：同任务在跑（body 带 `task_id`，useBackgroundTask 会转投
 * 轮询那个任务）；同步面板 / 定时任务在跑（只有 `detail` 文案），作为错误
 * 交给调用方提示。
 */
export async function syncLatestNews() {
  const { data } = await client.post('/latest-news/sync')
  return data
}

export async function updateLatestNews(id, payload) {
  const { data } = await client.put(`/latest-news/${id}`, payload)
  return data
}
