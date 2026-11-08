/**
 * 助手长期记忆与推荐反馈端点。
 *
 * 页面用到「读画像」「按借阅重建」「清除推荐记录」「重置全部记忆」
 * （`MemoryView.vue`）以及推荐反馈（`ChatBubble.vue`）。
 */
import client from './client'

export async function getProfile() {
  const { data } = await client.get('/memory/profile')
  return data
}

/** 自定义记忆条目。 */
export async function listMemoryItems(params = {}) {
  const { data } = await client.get('/memory/items', { params })
  return data
}

export async function createMemoryItem(body) {
  const { data } = await client.post('/memory/items', body)
  return data
}

export async function updateMemoryItem(itemId, body) {
  const { data } = await client.patch(`/memory/items/${itemId}`, body)
  return data
}

export async function deleteMemoryItem(itemId) {
  const { data } = await client.delete(`/memory/items/${itemId}`)
  return data
}

/** 显式阅读偏好。 */
export async function getReadingPreferences() {
  const { data } = await client.get('/memory/preferences')
  return data
}

export async function updateReadingPreferences(body) {
  const { data } = await client.put('/memory/preferences', body)
  return data
}

/** 更新资料可见性与院系/专业展示开关。 */
export async function updateProfileVisibility(payload) {
  const { data } = await client.patch('/memory/profile/visibility', payload)
  return data
}

/** 按借阅记录重建「由借阅派生」的偏好标签；对话记忆与推荐反馈不受影响。 */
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
