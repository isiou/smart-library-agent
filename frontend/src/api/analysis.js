/** AI 解读层前端 API：空间解读与阅读画像的生成与读取。 */
import client from './client'

// AI 解读层
// 设计与确定性分析刻意分开：GET 读缓存（快、免费），POST 才调用 LLM（3–10 秒、花钱）。
// 所以页面绝不能在加载时自动 POST。

/** 读取上次生成的空间解读。未生成过会抛 404。 */
export async function getSpaceAnalysis() {
  const { data } = await client.get('/analysis/space')
  return data
}

/** 生成/刷新空间解读（管理员）。force=true 忽略缓存重新生成。 */
export async function generateSpaceAnalysis(force = false) {
  const { data } = await client.post('/analysis/space', null, {
    params: force ? { force: true } : {},
    timeout: 0,
  })
  return data
}

/** 读取本人的阅读画像。未生成过会抛 404。 */
export async function getReaderAnalysis() {
  const { data } = await client.get('/analysis/reader')
  return data
}

/** 生成本人的阅读画像。 */
export async function generateReaderAnalysis(force = false) {
  const { data } = await client.post('/analysis/reader', null, {
    params: force ? { force: true } : {},
    timeout: 0,
  })
  return data
}
