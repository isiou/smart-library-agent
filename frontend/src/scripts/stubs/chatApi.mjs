// SSR 渲染用的对话 API 打桩

/** 创建会话信息 */
export async function createSession(_body = {}) {
  return { id: 'stub-session-0001', title: '新对话' }
}

/** 列出Sessions信息 */
export async function listSessions() {
  return { items: [] }
}

/** 删除会话信息 */
export async function deleteSession(_sessionId) {
  return {}
}

/** 获取消息信息 */
export async function getMessages(_sessionId) {
  return { items: [] }
}

/** 上传Attachment信息 */
export async function uploadAttachment(_file, _sessionId) {
  return { id: 'stub-attachment', name: 'stub.txt', chars: 0, preview: '' }
}

/** 形参面与真实实现一致（onToken 等回调由 store 传入）；SSR 下不会被调用 */
export function sendMessage(_sessionId, _content, _keepContext = false, _handlers = {}) {
  return Promise.resolve({ full_response: '', reasoning_seconds: 0 })
}
