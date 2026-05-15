import client from './client'

export async function createSession() {
  const { data } = await client.post('/chat/sessions', {})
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

export function sendMessage(
  sessionId,
  content,
  keepContext = false,
  { onToken, onDone, onError, onMetadata, onToolCall, onToolResult, onSources, signal },
) {
  const headers = { 'Content-Type': 'application/json' }
  const token = localStorage.getItem('auth_token')
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const baseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1'
  return fetch(`${baseUrl}/chat/messages`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ session_id: sessionId, content, keep_context: keepContext }),
    signal,
  }).then(async (response) => {
    if (response.status === 401) {
      localStorage.removeItem('auth_token')
      localStorage.removeItem('auth_user')
      import('../router').then(({ default: router }) => {
        router.push('/login')
      })
      throw new Error('Session expired')
    }
    if (!response.ok) {
      const err = await response.json().catch(() => ({ detail: response.statusText }))
      throw new Error(err.detail || 'Request failed')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      let event = ''
      for (const line of lines) {
        if (line.startsWith('event: ')) {
          event = line.slice(7).trim()
        } else if (line.startsWith('data: ')) {
          const dataStr = line.slice(6)
          try {
            const data = JSON.parse(dataStr)
            if (event === 'token') onToken?.(data)
            else if (event === 'done') onDone?.(data)
            else if (event === 'error') onError?.(data)
            else if (event === 'metadata') onMetadata?.(data)
            else if (event === 'tool_call') onToolCall?.(data)
            else if (event === 'tool_result') onToolResult?.(data)
            else if (event === 'sources') onSources?.(data)
          } catch {
            // skip unparseable
          }
        }
      }
    }
  })
}
