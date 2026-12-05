/** 知识库前端 API：条目 CRUD、向量索引与批量导入 */
import client, { uploadTimeoutForSize } from './client'

// 重新索引与导入在服务端同步执行并逐条算嵌入，远超共享的 30s 超时
const LONG_REQUEST = { timeout: 0 }

/** 列出Entries信息 */
export async function listEntries(params = {}) {
  const { data } = await client.get('/knowledge', { params })
  return data
}

// 知识库总览：条目总数、索引覆盖与分类数
/** 获取Stats信息 */
export async function getStats() {
  const { data } = await client.get('/knowledge/stats')
  return data
}

/** 获取Entry信息 */
export async function getEntry(id) {
  const { data } = await client.get(`/knowledge/${id}`)
  return data
}

/** 创建Entry信息 */
export async function createEntry(body) {
  const { data } = await client.post('/knowledge', body)
  return data
}

/** 更新Entry信息 */
export async function updateEntry(id, body) {
  const { data } = await client.put(`/knowledge/${id}`, body)
  return data
}

/** 删除Entry信息 */
export async function deleteEntry(id) {
  const { data } = await client.delete(`/knowledge/${id}`)
  return data
}

/**
 * 上传Pdf信息
 *
 * @param file 参数值
 * @param category 参数值
 * @param refine 参数值
 * @param refineProvider 参数值
 *
 * @returns 处理结果
 */
export async function uploadPdf(file, category = 'general', refine = false, refineProvider = '') {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  // 关闭时必须显式传 false，否则服务端默认值 `refine: bool = Form(True)` 会让开关失效
  form.append('refine', refine ? 'true' : 'false')
  if (refine) {
    // 留空表示沿用服务端的 REFINE_PROVIDER 设置
    if (refineProvider) form.append('refine_provider', refineProvider)
  }
  // 上传耗时与体积近似线性（上行 + 落盘 + 页数统计），按体积估算；不用 `timeout: 0`，否则 TCP 半断时弹窗会永远停在「上传中」
  const { data } = await client.post('/knowledge/upload-pdf', form, {
    timeout: uploadTimeoutForSize(file?.size),
  })
  return data
}

/** importWechat信息 */
export async function importWechat(body) {
  const { data } = await client.post('/knowledge/import-wechat', body, LONG_REQUEST)
  return data
}

/** reindexEntry信息 */
export async function reindexEntry(id) {
  const { data } = await client.post(`/knowledge/${id}/reindex`, null, LONG_REQUEST)
  return data
}

/** reindex信息 */
export async function reindexAll() {
  // 服务端同步为每个条目算嵌入，可能远超 30s 默认值 —— 客户端会先行中断， 而服务端仍在继续跑
  const { data } = await client.post('/knowledge/reindex-all', null, LONG_REQUEST)
  return data
}

// PDF 上传后的处理状态：`{ entry_id, status, is_vectorized }`，status 为 processing 时继续轮询
/** 获取Pdf状态 */
export async function getPdfStatus(entryId) {
  const { data } = await client.get(`/knowledge/upload-pdf/${entryId}/status`)
  return data
}
