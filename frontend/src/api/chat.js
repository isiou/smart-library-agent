/**
 * 对话端点：会话 CRUD + SSE 流式发消息。
 *
 * 流式部分不走 axios：`EventSource` 只能发 GET，而发消息是 POST + 请求体，
 * 于是用原生 `fetch` 手动按空行切帧（见 `parseFrame`）。代价是错误、鉴权、
 * 超时都要自己处理，所以这里的每个分支都必须显式覆盖。
 */
import client, { detailText, uploadTimeoutForSize } from './client'
import config from '../config'
import { drainFrames, parseFrame } from '../utils/sse'
import { getToken } from '../utils/session'
import { handleUnauthorized } from './session'

export async function createSession(body = {}) {
  const { data } = await client.post('/chat/sessions', body)
  return data
}

export async function listSessions() {
  const { data } = await client.get('/chat/sessions')
  return data
}

export async function getCapabilities() {
  const { data } = await client.get('/chat/capabilities')
  return data
}

export async function deleteSession(sessionId) {
  const { data } = await client.delete(`/chat/sessions/${sessionId}`)
  return data
}

// 重命名或置顶单条会话。
export async function updateSession(sessionId, body) {
  const { data } = await client.patch(`/chat/sessions/${sessionId}`, body)
  return data
}

// 批量置顶 / 取消置顶。
export async function pinSessions(sessionIds, pinned) {
  const { data } = await client.post('/chat/sessions/batch-pin', {
    session_ids: sessionIds,
    pinned,
  })
  return data
}

// 批量删除会话。
export async function deleteSessions(sessionIds) {
  const { data } = await client.post('/chat/sessions/batch-delete', {
    session_ids: sessionIds,
  })
  return data
}

export async function getMessages(sessionId) {
  const { data } = await client.get(`/chat/sessions/${sessionId}/messages`)
  return data
}

// 上传附件并取回抽取好的纯文本。
//
// 抽取在服务端做（PDF / DOCX / 纯文本），前端只拿到元数据与预览：
// `{id, name, mime, size, kind, chars, preview, downloadable}`
// （与后端 `AttachmentResponse` 对齐；`downloadable` 表示可凭 id 取回原件）。
// 用 `FormData` 让浏览器自己带 boundary —— 手写 `Content-Type: multipart/form-data`
// 会漏掉 boundary，服务端直接解析失败。
export async function uploadAttachment(file, sessionId) {
  const form = new FormData()
  form.append('file', file)
  // 游客的附件归属到会话；登录用户由后端按账号归属，不需要带 session_id。
  if (sessionId) form.append('session_id', sessionId)
  // 附件在请求内同步抽取正文，10–64MB 在慢网下远超全局 30s；按体积估算超时，
  // 但保留上限（不用 timeout: 0），否则半断连接会让输入框永远停在「上传中」。
  const { data } = await client.post('/chat/attachments', form, {
    timeout: uploadTimeoutForSize(file?.size),
  })
  return data
}

export async function downloadAttachment(attachmentId) {
  const { data } = await client.get(`/chat/attachments/${attachmentId}`, {
    responseType: 'blob',
  })
  return data
}

const HANDLERS = {
  token: 'onToken',
  // 工具轮如果先下发了正文再暴露工具调用，后端会让前端撤回这段前缀。
  token_reset: 'onTokenReset',
  done: 'onDone',
  error: 'onError',
  // metadata 帧只回执服务端 session_id，没有第二段载荷，前端不注册处理器
  //（保留帧，见后端 README 的 SSE 帧清单）；收到即被 parseFrame 之后的查找丢弃。
  tool_call: 'onToolCall',
  tool_result: 'onToolResult',
  // 书目与馆藏位置的结构化卡片：在 `done` 之前到达，由 `done` 挂到助手消息上。
  cards: 'onCards',
  sources: 'onSources',
  // 模型生成的会话标题在 `done` 之前到达（见后端 `_settle_title`）。
  title: 'onTitle',
  // 思考内容（开了「深度思考」才有）：与 `token` 分开走，前端渲染成折叠块。
  reasoning: 'onReasoning',
}

export function sendMessage(
  sessionId,
  content,
  keepContext = false,
  {
    onToken,
    onTokenReset,
    onDone,
    onError,
    onToolCall,
    onToolResult,
    onCards,
    onSources,
    onTitle,
    onReasoning,
    signal,
    persona,
    useReaderProfile = true,
    deepThink = false,
    webSearch = false,
    attachmentIds,
  },
) {
  const handlers = {
    onToken,
    onTokenReset,
    onDone,
    onError,
    onToolCall,
    onToolResult,
    onCards,
    onSources,
    onTitle,
    onReasoning,
  }

  const headers = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const body = { session_id: sessionId, content, keep_context: keepContext }
  body.use_reader_profile = useReaderProfile
  // 提问时的三个开关；关着的时候不传，让后端默认值生效而不是收到一堆 false
  if (deepThink) body.deep_think = true
  if (webSearch) body.web_search = true
  if (attachmentIds?.length) body.attachment_ids = attachmentIds
  // 虚拟馆员人格（Tier 1.4）：未设置时不传，让后端的默认值生效，
  // 而不是把空字符串当成一次显式选择。
  if (persona) body.persona = persona

  return fetch(`${config.apiBaseUrl}/chat/messages`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  }).then(async (response) => {
    if (response.status === 401) {
      // 带上本次请求的凭据：换号后迟到的 401 不能清掉新登录态。
      await handleUnauthorized(token)
      throw new Error('登录状态已过期，请重新登录')
    }
    if (!response.ok) {
      const err = await response.json().catch(() => ({ detail: response.statusText }))
      throw new Error(detailText(err.detail) || '请求失败，请稍后重试')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    const dispatch = (rawFrame) => {
      const frame = parseFrame(rawFrame)
      if (!frame) return
      const name = HANDLERS[frame.event]
      if (name) handlers[name]?.(frame.data)
    }

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })

      // 兼容 LF 与 CRLF；只有完整的帧（以空行收尾）才派发。
      buffer = drainFrames(buffer, dispatch)
    }

    // 服务端没有以空行收尾就关闭连接时，最后一帧仍然要处理。
    if (buffer.trim()) dispatch(buffer)
  })
}
