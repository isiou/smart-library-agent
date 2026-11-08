// SSR 渲染用的对话 API 打桩。
//
// ChatView 经 `stores/chat` 间接依赖 `src/api/chat.js`；SSR 不执行 onMounted，
// 这些函数在渲染期间一次都不会被调用。打桩的意义与 adminApi 相同：
// 一是把真实的 axios 客户端挡在模块图之外（SSR 下不该发起任何请求），
// 二是守住「store 调用了不存在的导出」这一类问题。
// 导出面必须与 `src/api/chat.js` 一致：少一个导出，调用点在运行时才会拿到
// undefined。改动真实模块时同步这里。

export async function createSession(_body = {}) {
  return { id: 'stub-session-0001', title: '新对话' }
}

export async function listSessions() {
  return { items: [] }
}

export async function deleteSession(_sessionId) {
  return {}
}

export async function deleteAllSessions() {
  return {}
}

export async function getMessages(_sessionId) {
  return { items: [] }
}

export async function uploadAttachment(_file, _sessionId) {
  return { id: 'stub-attachment', name: 'stub.txt', chars: 0, preview: '' }
}

/** 形参面与真实实现一致（onToken 等回调由 store 传入）；SSR 下不会被调用。 */
export function sendMessage(_sessionId, _content, _keepContext = false, _handlers = {}) {
  return Promise.resolve({ full_response: '', reasoning_seconds: 0 })
}
