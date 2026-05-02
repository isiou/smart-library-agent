import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as chatApi from '../api/chat'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref([])
  const currentSessionId = ref(null)
  const messages = ref({})
  const isStreaming = ref(false)
  const streamBuffer = ref('')
  const toolCalls = ref([])
  const error = ref(null)

  const currentMessages = computed(() =>
    currentSessionId.value ? messages.value[currentSessionId.value] || [] : [],
  )

  async function createSession() {
    const session = await chatApi.createSession()
    sessions.value.unshift(session)
    currentSessionId.value = session.id
    messages.value[session.id] = []
    return session
  }

  async function loadSessions() {
    sessions.value = await chatApi.listSessions()
  }

  async function loadHistory(sessionId) {
    currentSessionId.value = sessionId
    if (!messages.value[sessionId]) {
      messages.value[sessionId] = await chatApi.getMessages(sessionId)
    }
  }

  async function deleteCurrentSession() {
    if (!currentSessionId.value) return
    await chatApi.deleteSession(currentSessionId.value)
    sessions.value = sessions.value.filter((s) => s.id !== currentSessionId.value)
    delete messages.value[currentSessionId.value]
    currentSessionId.value = sessions.value[0]?.id || null
  }

  function addUserMessage(content) {
    if (!currentSessionId.value) return
    if (!messages.value[currentSessionId.value]) {
      messages.value[currentSessionId.value] = []
    }
    messages.value[currentSessionId.value].push({
      role: 'user',
      content,
      tools_used: null,
    })
  }

  function finalizeStream(response) {
    if (!currentSessionId.value) return
    const toolsUsedStr =
      toolCalls.value.length > 0
        ? JSON.stringify(toolCalls.value.map((t) => `${t.tool}: ${t.content || ''}`))
        : null
    messages.value[currentSessionId.value].push({
      role: 'assistant',
      content: response.full_response,
      tools_used: toolsUsedStr,
    })
    streamBuffer.value = ''
    toolCalls.value = []
    isStreaming.value = false
  }

  function clearStream() {
    streamBuffer.value = ''
    toolCalls.value = []
    isStreaming.value = false
  }

  async function sendMessage(content) {
    if (!currentSessionId.value) {
      await createSession()
    }

    error.value = null
    isStreaming.value = true
    streamBuffer.value = ''
    toolCalls.value = []
    addUserMessage(content)

    try {
      await chatApi.sendMessage(currentSessionId.value, content, {
        onToken: (data) => {
          streamBuffer.value += data.text
        },
        onToolCall: (data) => {
          toolCalls.value.push({ tool: data.tool, args: data.args, status: 'running', content: '' })
        },
        onToolResult: (data) => {
          const last = toolCalls.value.find((t) => t.tool === data.tool && t.status === 'running')
          if (last) {
            last.status = 'done'
            last.content = data.content
          } else {
            toolCalls.value.push({ tool: data.tool, args: '', status: 'done', content: data.content })
          }
        },
        onDone: (data) => {
          finalizeStream(data)
        },
        onError: (data) => {
          error.value = data.detail || 'Unknown error'
          isStreaming.value = false
        },
      })
    } catch (e) {
      error.value = e.message
      isStreaming.value = false
    }
  }

  return {
    sessions,
    currentSessionId,
    messages,
    isStreaming,
    streamBuffer,
    toolCalls,
    error,
    currentMessages,
    createSession,
    loadSessions,
    loadHistory,
    deleteCurrentSession,
    sendMessage,
    clearStream,
  }
})
