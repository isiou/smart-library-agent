/** 活动中心前端 API：目录、草稿与发布、公众号导入与 AI 整理 */
import client from './client'

// 活动中心 学生可读、管理员可写

// 活动目录
/**
 * 列出Activities信息
 *
 * @returns 处理结果
 */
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

/** 获取活动信息 */
export async function getActivity(id) {
  const { data } = await client.get(`/activities/${id}`)
  return data
}

/** 创建活动信息 */
export async function createActivity(payload) {
  const { data } = await client.post('/activities', payload)
  return data
}

/** 更新活动信息 */
export async function updateActivity(id, payload) {
  const { data } = await client.put(`/activities/${id}`, payload)
  return data
}

/** 删除活动信息 */
export async function deleteActivity(id) {
  const { data } = await client.delete(`/activities/${id}`)
  return data
}

// 批量粘贴公众号链接导入
/** import活动Urls信息 */
export async function importActivityUrls(urls, { kind = '' } = {}) {
  const { data } = await client.post('/activities/import-urls', { urls, kind })
  return data
}

// 走微信公众号 API 同步
/** 同步WechatActivities信息 */
export async function syncWechatActivities({ account = '', limit = 10 } = {}) {
  const { data } = await client.post('/activities/sync-wechat', { account, limit }, { timeout: 0 })
  return data
}

// 公众号同步是否已配置，以及该配什么
/** 获取Wechat状态 */
export async function getWechatStatus() {
  const { data } = await client.get('/activities/wechat-status')
  return data
}

// AI 整理 会真实调用 LLM（每条 8–20 秒、按条计费），所以都是显式 POST，绝不随页面加载触发

// AI 整理单条：重排正文 + 抽取时间/地点/主办 + 回填校验依据
/** refine活动信息 */
export async function refineActivity(id, provider = '') {
  const { data } = await client.post(`/activities/${id}/refine`, null, {
    params: provider ? { provider } : {},
    timeout: 0,
  })
  return data
}

// 批量整理
/** refineActivities信息 */
export async function refineActivities({ ids = [], limit = 50, provider = '' } = {}) {
  const { data } = await client.post('/activities/refine-batch', { ids, limit, provider })
  return data
}
