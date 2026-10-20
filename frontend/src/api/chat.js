/**
 * 对话端点：会话 CRUD + SSE 流式发消息。
 *
 * 流式部分不走 axios：`EventSource` 只能发 GET，而发消息是 POST + 请求体，
 * 于是用原生 `fetch` 手动按空行切帧（见 `parseFrame`）。代价是错误、鉴权、
 * 超时都要自己处理，所以这里的每个分支都必须显式覆盖。
 */
import client, { detailText } from './client'
import config from '../config'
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

export async function deleteSession(sessionId) {
  const { data } = await client.delete(`/chat/sessions/${sessionId}`)
  return data
}

export async function deleteAllSessions() {
  const { data } = await client.delete('/chat/sessions')
  return data
}

export async function getMessages(sessionId) {
  const { data } = await client.get(`/chat/sessions/${sessionId}/messages`)
  return data
}

/**
 * 上传附件并取回抽取好的纯文本。
 *
 * 抽取在服务端做（PDF / DOCX / 纯文本），前端只拿到 `{id, name, chars, preview}`。
 * 用 `FormData` 让浏览器自己带 boundary —— 手写 `Content-Type: multipart/form-data`
 * 会漏掉 boundary，服务端直接解析失败。
 */
export async function uploadAttachment(file) {
  const form = new FormData()
  form.append('file', file)
  const { data } = await client.post('/chat/attachments', form)
  return data
}

const HANDLERS = {
  token: 'onToken',
  done: 'onDone',
  error: 'onError',
  metadata: 'onMetadata',
  tool_call: 'onToolCall',
  tool_result: 'onToolResult',
  sources: 'onSources',
  // 模型生成的会话标题在 `done` 之前到达（见后端 `_settle_title`）。
  title: 'onTitle',
  // 思考内容（开了「深度思考」才有）：与 `token` 分开走，前端渲染成折叠块。
  reasoning: 'onReasoning',
}

/**
 * 解析一个 SSE 帧（两个空行之间的文本）。
 *
 * 帧以空行分隔，`event:` 只对它所在的那一帧有效。
 * 回归绊线：把 `event` 留在读取循环的外层变量里，每个网络分块都会把它重置 ——
 * 分块边界正好落在 `event:` 与 `data:` 之间时整帧被静默丢弃，
 * 包括 `done`（界面卡在流式中）和 `sources`（引用丢失）。
 *
 * 按 SSE 规范，重复出现的 `data:` 行属于同一份载荷，用 "\n" 连接。
 */
function parseFrame(rawFrame) {
  let event = 'message'
  const dataLines = []

  for (const rawLine of rawFrame.split('\n')) {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (!line || line.startsWith(':')) continue // 空行，或注释/心跳
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).replace(/^ /, ''))
    }
  }

  if (dataLines.length === 0) return null
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) }
  } catch {
    return null // 无法解析的帧直接跳过，绝不能让整条流断掉
  }
}

export function sendMessage(
  sessionId,
  content,
  keepContext = false,
  {
    onToken,
    onDone,
    onError,
    onMetadata,
    onToolCall,
    onToolResult,
    onSources,
    onTitle,
    onReasoning,
    signal,
    persona,
    useReaderProfile = true,
    deepThink = false,
    webSearch = false,
    attachmentId,
  },
) {
  const handlers = {
    onToken,
    onDone,
    onError,
    onMetadata,
    onToolCall,
    onToolResult,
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
  if (attachmentId) body.attachment_id = attachmentId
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
      await handleUnauthorized()
      throw new Error('登录状态已过期，请重新登录')
    }
    if (!response.ok) {
      const err = await response.json().catch(() => ({ detail: response.statusText }))
      throw new Error(detailText(err.detail) || 'Request failed')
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

      // 只有完整的帧（以空行收尾）才派发，半个帧继续留在缓冲里等后续分块。
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        resolveFrame(dispatch, buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        boundary = buffer.indexOf('\n\n')
      }
    }

    // 服务端没有以空行收尾就关闭连接时，最后一帧仍然要处理。
    if (buffer.trim()) dispatch(buffer)
  })
}

/** 帧以 `\r\n\r\n` 分隔时，切出来的帧尾会多一个 CR，派发前去掉。 */
function resolveFrame(dispatch, rawFrame) {
  dispatch(rawFrame.endsWith('\r') ? rawFrame.slice(0, -1) : rawFrame)
}
