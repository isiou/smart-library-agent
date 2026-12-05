/** AI 解读层前端 API：空间解读与阅读画像的生成与读取 */
import client from './client'

// AI 解读层 设计与确定性分析刻意分开：GET 读缓存（快、免费），POST 才调用 LLM（3–10 秒、花钱）

// 读取上次生成的空间解读
/** 获取空间分析信息 */
export async function getSpaceAnalysis() {
  const { data } = await client.get('/analysis/space')
  return data
}

// 生成/刷新空间解读（管理员）
/** generate空间分析信息 */
export async function generateSpaceAnalysis(force = false) {
  const { data } = await client.post('/analysis/space', null, {
    params: force ? { force: true } : {},
    timeout: 0,
  })
  return data
}

// 读取本人的阅读画像
/** 获取Reader分析信息 */
export async function getReaderAnalysis() {
  const { data } = await client.get('/analysis/reader')
  return data
}

// 生成本人的阅读画像
/** generateReader分析信息 */
export async function generateReaderAnalysis(force = false) {
  const { data } = await client.post('/analysis/reader', null, {
    params: force ? { force: true } : {},
    timeout: 0,
  })
  return data
}
