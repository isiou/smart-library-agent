/**
 * 助手长期记忆与推荐反馈端点。
 *
 * 页面用到「读画像」「按借阅重建」「清除推荐记录」「重置全部记忆」
 * （`MemoryView.vue`）以及推荐反馈（`ChatBubble.vue`）。上下文读写
 * （context / persist / clear）是早期设计残留，前端没有任何调用点，已删除。
 */
import client from './client'

export async function getProfile() {
  const { data } = await client.get('/memory/profile')
  return data
}

/** 按借阅记录重建「由借阅派生」的偏好标签；对话记忆与推荐反馈不受影响。 */
/** 更新资料可见性与院系/专业展示开关。 */
export async function updateProfileVisibility(payload) {
  const { data } = await client.patch('/memory/profile/visibility', payload)
  return data
}

export async function rebuildMemory() {
  const { data } = await client.post('/memory/rebuild')
  return data
}

export async function resetMemory() {
  const { data } = await client.delete('/memory/reset')
  return data
}

/** 只清除当前用户的推荐记录；偏好标签、对话历史不受影响。 */
export async function clearRecommendations() {
  const { data } = await client.delete('/memory/recommendations')
  return data
}

export async function sendFeedback(bookTitle, interested) {
  const { data } = await client.post('/memory/recommendation/feedback', {
    book_title: bookTitle,
    interested,
  })
  return data
}
