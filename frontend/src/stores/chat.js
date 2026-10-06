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
  // Profile use is independent from chat-history retention and can be turned off.
  const useReaderProfile = ref(localStorage.getItem('chat_reader_profile') !== 'false')
  // Virtual-librarian persona (Tier 1.4). Persisted so the choice survives a reload;
  // an unknown/stale key is ignored by the backend and falls back to the default.
  const persona = ref(localStorage.getItem('chat_persona') || '')
  const error = ref(null)

  // Per-session streaming state — survives session switches
  const streamStates = ref({}) // { [sid]: { buffer, toolCalls, sources, step, callIndex, abortController } }
  const abortController = ref(null)

  function _ensureStreamState(sid) {
    if (!streamStates.value[sid]) {
      streamStates.value[sid] = { buffer: '', toolCalls: [], sources: null, step: null, callIndex: 0 }
    }
  }

  /**
   * Clear one stream's fields IN PLACE.
   *
   * Replacing the whole `streamStates[sid]` object while another stream still
   * holds a reference to the old one made that stream's live text, tool cards and
   * citations invisible (it kept appending to the orphaned object).
   */
  function _resetStreamFields(st) {
    if (!st) return
    st.buffer = ''
    st.toolCalls = []
    st.sources = null
    st.step = null
    st.callIndex = 0
    st.settled = true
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

  /**
   * Drop all LOCAL chat state without touching the server.
   *
   * This is what an identity change (login/logout) needs. The destructive
   * `deleteAllSessions()` below must only be called from an explicit
   * "clear all conversations" action by the user.
   */
  function clearLocalSessions() {
    if (abortController.value) {
      abortController.value.abort()
      abortController.value = null
    }
    sessions.value = []
    messages.value = {}
    streamStates.value = {}
    currentSessionId.value = null
    isStreaming.value = false
    streamingSessionId.value = null
    error.value = null
    _guestId = ''
  }

  /**
   * Permanently delete every conversation of the signed-in user, server-side.
   *
   * DESTRUCTIVE. Never call this as part of a login/identity reset — doing so
   * wiped an account's entire history merely because the user signed in (the
   * auth flag flips to true first, so the request went out authenticated).
   */
  async function deleteAllSessions() {
    if (abortController.value) {
      abortController.value.abort()
      abortController.value = null
    }
    if (authStore.isAuthenticated) {
      await chatApi.deleteAllSessions()
    }
    clearLocalSessions()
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
    // Re-entrancy guard. Two concurrent sends for the same session used to
    // corrupt the shared stream state (the aborted one reset the object the live
    // one was still appending to).
    if (isStreaming.value) {
      return
    }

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
    st.callIndex = 0
    // Set by whichever terminal path handles this stream, so `finally` knows
    // whether it still needs to persist a partial answer and reset the flags.
    st.settled = false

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
        persona: persona.value || undefined,
        useReaderProfile: useReaderProfile.value,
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
          st.step = { text: '正在查找相关资料', status: 'running' }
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
          st.step = { text: '资料已查到，正在整理回答', status: 'done' }
        },
        onSources: (data) => {
          st.sources = data.items || []
        },
        onDone: (data) => {
          st.settled = true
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
          _resetStreamFields(st)
          if (abortController.value && abortController.value.signal === signal) {
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
        },
        onError: (data) => {
          st.settled = true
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
          _resetStreamFields(st)
        },
      })
    } catch (e) {
      st.settled = true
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
      _resetStreamFields(st)
    } finally {
      // Guarantees the UI can never be left permanently "streaming".
      //
      // Flags used to be cleared only from onDone/onError/catch, so a stream that
      // ended cleanly *without* a terminal frame (a dropped `done`, a proxy idle
      // timeout, a worker restart) left the input disabled and the blinking
      // bubble forever, and discarded the partial answer. Only this stream's own
      // sentinel is touched, so a newer stream is never clobbered.
      if (abortController.value && abortController.value.signal === signal) {
        if (st.buffer && !st.settled) {
          if (!messages.value[sid]) messages.value[sid] = []
          messages.value[sid].push({
            role: 'assistant',
            content: st.buffer + '\n\n[响应未正常结束]',
            tools_used: null,
            toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
            sources: st.sources,
          })
          error.value = error.value || '响应未正常结束，已保留收到的部分内容'
        }
        isStreaming.value = false
        streamingSessionId.value = null
        abortController.value = null
      }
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
    useReaderProfile,
    persona,
    error,
    currentMessages,
    createSession,
    loadSessions,
    loadHistory,
    deleteSession,
    deleteCurrentSession,
    deleteAllSessions,
    clearLocalSessions,
    sendMessage,
    clearStream,
  }
})
