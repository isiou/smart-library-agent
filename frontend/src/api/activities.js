/** 活动中心前端 API：目录、草稿与发布、公众号导入与 AI 整理。 */
import client from './client'

// 活动中心
// 学生可读、管理员可写。读取不需要任何凭据，写入由后端 require_admin 把关。
//
// 关于 include_unpublished：只有管理员传它才生效 —— 后端会忽略非管理员的该参数，
// 所以这里可以放心地按角色传。

/** 活动目录。when: upcoming / ongoing / past / 空(全部) */
export async function listActivities({
  when = '',
  kind = '',
  q = '',
  includeUnpublished = false,
  page = 1,
  size = 20,
} = {}) {
  const { data } = await client.get('/activities', {
    params: {
      when,
      kind,
      q,
      include_unpublished: includeUnpublished,
      page,
      size,
    },
  })
  return data
}

export async function getActivity(id) {
  const { data } = await client.get(`/activities/${id}`)
  return data
}

export async function createActivity(payload) {
  const { data } = await client.post('/activities', payload)
  return data
}

export async function updateActivity(id, payload) {
  const { data } = await client.put(`/activities/${id}`, payload)
  return data
}

export async function deleteActivity(id) {
  const { data } = await client.delete(`/activities/${id}`)
  return data
}

/** 批量粘贴公众号链接导入。不需要任何凭据，是最常用的同步方式。 */
export async function importActivityUrls(urls, { kind = '' } = {}) {
  const { data } = await client.post('/activities/import-urls', { urls, kind }, { timeout: 0 })
  return data
}

/** 走微信公众号 API 同步。未配置凭据时后端返回 503 + 可操作提示。 */
export async function syncWechatActivities({ account = '', limit = 10 } = {}) {
  const { data } = await client.post('/activities/sync-wechat', { account, limit }, { timeout: 0 })
  return data
}

/** 公众号同步是否已配置，以及该配什么。 */
export async function getWechatStatus() {
  const { data } = await client.get('/activities/wechat-status')
  return data
}

// AI 整理
// 会真实调用 LLM（每条 8–20 秒、按条计费），所以都是显式 POST，绝不随页面加载触发。

/** AI 整理单条：重排正文 + 抽取时间/地点/主办 + 回填校验依据。 */
export async function refineActivity(id, provider = '') {
  const { data } = await client.post(`/activities/${id}/refine`, null, {
    params: provider ? { provider } : {},
    timeout: 0,
  })
  return data
}

/** 批量整理。ids 为空时整理所有待整理的（pending / failed）。 */
export async function refineActivities({ ids = [], limit = 50, provider = '' } = {}) {
  const { data } = await client.post('/activities/refine-batch', { ids, limit, provider }, { timeout: 0 })
  return data
}
