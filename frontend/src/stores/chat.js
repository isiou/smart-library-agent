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
  const ragSources = ref(null)
  const currentStep = ref(null)
  const keepContext = ref(true)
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

  async function deleteSession(sessionId) {
    await chatApi.deleteSession(sessionId)
    sessions.value = sessions.value.filter((s) => s.id !== sessionId)
    delete messages.value[sessionId]
    if (currentSessionId.value === sessionId) {
      currentSessionId.value = sessions.value[0]?.id || null
    }
  }

  async function deleteCurrentSession() {
    if (!currentSessionId.value) return
    await deleteSession(currentSessionId.value)
  }

  async function deleteAllSessions() {
    await chatApi.deleteAllSessions()
    sessions.value = []
    messages.value = {}
    currentSessionId.value = null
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
    const completedCalls = toolCalls.value.length > 0 ? [...toolCalls.value] : null
    const toolsUsedStr = completedCalls
      ? JSON.stringify(completedCalls.map((t) => `${t.tool}: ${t.content || ''}`))
      : null
    messages.value[currentSessionId.value].push({
      role: 'assistant',
      content: response.full_response,
      tools_used: toolsUsedStr,
      toolCalls: completedCalls, // structured data for card rendering
      sources: ragSources.value,
    })
    streamBuffer.value = ''
    toolCalls.value = []
    ragSources.value = null
    currentStep.value = null
    isStreaming.value = false
  }

  function clearStream() {
    streamBuffer.value = ''
    toolCalls.value = []
    ragSources.value = null
    currentStep.value = null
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
    ragSources.value = null
    currentStep.value = null
    addUserMessage(content)

    try {
      await chatApi.sendMessage(currentSessionId.value, content, keepContext.value, {
        onToken: (data) => {
          streamBuffer.value += data.text
          currentStep.value = null // clear step when text starts
        },
        onToolCall: (data) => {
          toolCalls.value.push({ tool: data.tool, args: data.args, status: 'running', content: '' })
          const label = data.tool === 'search_knowledge_base' ? '检索知识库' : `调用工具: ${data.tool}`
          currentStep.value = { text: label, status: 'running' }
        },
        onToolResult: (data) => {
          const last = toolCalls.value.find((t) => t.tool === data.tool && t.status === 'running')
          if (last) {
            last.status = 'done'
            last.content = data.content
          } else {
            toolCalls.value.push({ tool: data.tool, args: '', status: 'done', content: data.content })
          }
          currentStep.value = { text: `完成: ${data.tool}`, status: 'done' }
        },
        onSources: (data) => {
          ragSources.value = data.items || []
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
    ragSources,
    currentStep,
    keepContext,
    error,
    currentMessages,
    createSession,
    loadSessions,
    loadHistory,
    deleteSession,
    deleteCurrentSession,
    deleteAllSessions,
    sendMessage,
    clearStream,
  }
})
