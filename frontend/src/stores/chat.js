import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as chatApi from '../api/chat'
import { useAuthStore } from './auth'

let _guestId = ''

function _guestSessionId(forceNew = false) {
  if (!_guestId || forceNew) {
    const randomHex = Math.random().toString(36).substring(2, 10) + Date.now().toString(36)
    _guestId = 'guest-' + randomHex
  }
  return _guestId
}

export const useChatStore = defineStore('chat', () => {
  const authStore = useAuthStore()
  const sessions = ref([])
  const currentSessionId = ref(null)
  const messages = ref({})
  const isStreaming = ref(false)
  const streamingSessionId = ref(null)
  const keepContext = ref(true)
  const error = ref(null)

  // Per-session streaming state — survives session switches
  const streamStates = ref({}) // { [sid]: { buffer, toolCalls, sources, step, callIndex, abortController } }
  const abortController = ref(null)

  function _ensureStreamState(sid) {
    if (!streamStates.value[sid]) {
      streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
    }
  }

  // Computed: current session's streaming data
  const streamBuffer = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.buffer || '' : ''
  })
  const toolCalls = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.toolCalls || [] : []
  })
  const ragSources = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.sources || null : null
  })
  const currentStep = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.step || null : null
  })

  const currentMessages = computed(() =>
    currentSessionId.value ? messages.value[currentSessionId.value] || [] : [],
  )

  async function createSession() {
    if (!authStore.isAuthenticated) {
      const id = _guestSessionId(true)
      currentSessionId.value = id
      messages.value[id] = []
      return { id }
    }
    const session = await chatApi.createSession()
    sessions.value.unshift(session)
    currentSessionId.value = session.id
    messages.value[session.id] = []
    return session
  }

  async function loadSessions() {
    if (!authStore.isAuthenticated) return
    sessions.value = await chatApi.listSessions()
  }

  async function loadHistory(sessionId) {
    currentSessionId.value = sessionId
    if (!authStore.isAuthenticated) return
    if (!messages.value[sessionId]) {
      messages.value[sessionId] = await chatApi.getMessages(sessionId)
    }
  }

  async function deleteSession(sessionId) {
    if (streamingSessionId.value === sessionId && abortController.value) {
      abortController.value.abort()
      abortController.value = null
      isStreaming.value = false
      streamingSessionId.value = null
    }
    if (authStore.isAuthenticated) {
      await chatApi.deleteSession(sessionId)
    }
    sessions.value = sessions.value.filter((s) => s.id !== sessionId)
    delete messages.value[sessionId]
    delete streamStates.value[sessionId]
    if (currentSessionId.value === sessionId) {
      currentSessionId.value = sessions.value[0]?.id || null
      if (currentSessionId.value) {
        loadHistory(currentSessionId.value)
      }
    }
  }

  async function deleteCurrentSession() {
    if (!currentSessionId.value) return
    await deleteSession(currentSessionId.value)
  }

  async function deleteAllSessions() {
    if (abortController.value) {
      abortController.value.abort()
      abortController.value = null
    }
    if (authStore.isAuthenticated) {
      await chatApi.deleteAllSessions()
    }
    sessions.value = []
    messages.value = {}
    streamStates.value = {}
    currentSessionId.value = null
    isStreaming.value = false
    streamingSessionId.value = null
    _guestId = ''
  }

  function clearStream() {
    if (abortController.value) {
      abortController.value.abort()
      abortController.value = null
    }
    const sid = streamingSessionId.value || currentSessionId.value
    if (sid && streamStates.value[sid]) {
      streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
    }
    isStreaming.value = false
    streamingSessionId.value = null
  }

  async function sendMessage(content) {
    try {
      if (!currentSessionId.value) {
        await createSession()
      }
    } catch (e) {
      error.value = e.message
      return
    }

    // Capture session ID — prevents cross-session pollution if user switches tabs mid-stream
    const sid = currentSessionId.value

    error.value = null
    isStreaming.value = true
    streamingSessionId.value = sid

    // Init per-session streaming state
    _ensureStreamState(sid)
    const st = streamStates.value[sid]
    st.buffer = ''
    st.toolCalls = []
    st.sources = null
    st.step = null

    // Add user message to the captured session
    if (!messages.value[sid]) messages.value[sid] = []
    messages.value[sid].push({ role: 'user', content, tools_used: null })

    // Abort any in-flight stream
    if (abortController.value) abortController.value.abort()
    abortController.value = new AbortController()
    const signal = abortController.value.signal

    try {
      await chatApi.sendMessage(sid, content, keepContext.value, {
        signal,
        onToken: (data) => {
          st.buffer += data.text
          st.step = null
        },
        onToolCall: (data) => {
          st.callIndex = (st.callIndex || 0) + 1
          st.toolCalls.push({
            tool: data.tool,
            args: data.args,
            status: 'running',
            content: '',
            callIndex: st.callIndex,
          })
          const label = data.tool === 'search_knowledge_base' ? '检索知识库' : `调用工具: ${data.tool}`
          st.step = { text: label, status: 'running' }
        },
        onToolResult: (data) => {
          // Match newest running tool call for this tool name
          const matches = st.toolCalls.filter((t) => t.tool === data.tool && t.status === 'running')
          const last = matches.length > 0 ? matches[matches.length - 1] : null
          if (last) {
            last.status = 'done'
            last.content = data.content
          } else {
            st.toolCalls.push({
              tool: data.tool,
              args: '',
              status: 'done',
              content: data.content,
              callIndex: -1,
            })
          }
          st.step = { text: `完成: ${data.tool}`, status: 'done' }
        },
        onSources: (data) => {
          st.sources = data.items || []
        },
        onDone: (data) => {
          const full = data.full_response
          const completedCalls = st.toolCalls.length > 0 ? [...st.toolCalls] : null
          const toolsUsedStr = completedCalls
            ? JSON.stringify(completedCalls.map((t) => `${t.tool}: ${t.content || ''}`))
            : null
          // Write to captured session, not current session
          if (!messages.value[sid]) messages.value[sid] = []
          messages.value[sid].push({
            role: 'assistant',
            content: full || st.buffer,
            tools_used: toolsUsedStr,
            toolCalls: completedCalls,
            sources: st.sources,
          })
          // Clear this session's streaming state
          streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
          if (abortController.value && abortController.value.signal === signal) {
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
        },
        onError: (data) => {
          // Save partial response
          if (st.buffer) {
            if (!messages.value[sid]) messages.value[sid] = []
            messages.value[sid].push({
              role: 'assistant',
              content: st.buffer + '\n\n[响应中断]',
              tools_used: null,
              toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
              sources: st.sources,
            })
          }
          if (abortController.value && abortController.value.signal === signal) {
            error.value = data.detail || 'Unknown error'
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
          streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
        },
      })
    } catch (e) {
      // Save partial response
      if (st.buffer) {
        if (!messages.value[sid]) messages.value[sid] = []
        messages.value[sid].push({
          role: 'assistant',
          content: st.buffer + '\n\n[响应中断: ' + e.message + ']',
          tools_used: null,
          toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
          sources: st.sources,
        })
      }
      if (abortController.value && abortController.value.signal === signal) {
        error.value = e.message
        isStreaming.value = false
        streamingSessionId.value = null
        abortController.value = null
      }
      streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
    }
  }

  return {
    sessions,
    currentSessionId,
    messages,
    isStreaming,
    streamingSessionId,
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
