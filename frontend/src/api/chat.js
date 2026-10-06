import client from './client'
import config from '../config'
import { currentToken, handleUnauthorized } from './session'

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

const HANDLERS = {
  token: 'onToken',
  done: 'onDone',
  error: 'onError',
  metadata: 'onMetadata',
  tool_call: 'onToolCall',
  tool_result: 'onToolResult',
  sources: 'onSources',
}

/**
 * Parse one SSE frame (the text between two blank lines).
 *
 * Frames are delimited by a blank line, and `event:` only applies to the frame it
 * appears in. The previous implementation kept `event` in the *read* loop, so it
 * was reset on every network chunk: whenever a chunk boundary fell between
 * `event:` and `data:` the whole frame was silently dropped — including `done`
 * (which stranded the UI mid-stream) and `sources` (losing the citations).
 *
 * Per the SSE spec, repeated `data:` lines belong to one payload and are joined
 * with "\n".
 */
function parseFrame(rawFrame) {
  let event = 'message'
  const dataLines = []

  for (const rawLine of rawFrame.split('\n')) {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (!line || line.startsWith(':')) continue // blank or comment/keep-alive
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
    return null // unparseable frame: skip it, never kill the stream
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
    signal,
    persona,
    useReaderProfile = true,
  },
) {
  const handlers = { onToken, onDone, onError, onMetadata, onToolCall, onToolResult, onSources }

  const headers = { 'Content-Type': 'application/json' }
  const token = currentToken()
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const body = { session_id: sessionId, content, keep_context: keepContext }
  body.use_reader_profile = useReaderProfile
  // Virtual-librarian persona (Tier 1.4). Omitted when unset so the backend default
  // applies rather than sending an empty string.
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
      throw new Error(formatDetail(err.detail) || 'Request failed')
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

      // Only complete frames (terminated by a blank line) are dispatched, so a
      // partial frame stays buffered until the rest of it arrives.
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        resolveFrame(dispatch, buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        boundary = buffer.indexOf('\n\n')
      }
    }

    // A server that closed without a trailing blank line still gets its last
    // frame processed.
    if (buffer.trim()) dispatch(buffer)
  })
}

/** `\r\n\r\n` arrives as `\r\n\r\n`; strip the stray CR before dispatching. */
function resolveFrame(dispatch, rawFrame) {
  dispatch(rawFrame.endsWith('\r') ? rawFrame.slice(0, -1) : rawFrame)
}

/** FastAPI returns `detail` as a string, or an array of errors for 422. */
export function formatDetail(detail) {
  if (!detail) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (typeof item === 'string' ? item : item?.msg || JSON.stringify(item)))
      .join('；')
  }
  return typeof detail === 'object' ? JSON.stringify(detail) : String(detail)
}
