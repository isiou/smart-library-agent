/**
 * 对话状态：会话列表、按会话缓存的消息、以及每个会话独立的流式状态。
 *
 * 流式状态按会话隔离（`streamStates[sid]`）：切换会话时另一条仍在进行的流
 * 必须继续往它自己的对象里追加，否则用户切回来会看到一片空白。
 * 与之配套的规则是「原地清空字段」而不是替换对象 —— 见 `_resetStreamFields`。
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as chatApi from '../api/chat'
import { detailText, extractErrorMessage } from '../api/client'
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
  // 读者画像开关与对话历史的保留策略相互独立，可以单独关掉。
  const useReaderProfile = ref(localStorage.getItem('chat_reader_profile') !== 'false')
  // 虚拟馆员人格（Tier 1.4）：持久化，刷新后仍保留选择；
  // 后端遇到未知/过期的键会忽略并退回默认人格。
  const persona = ref(localStorage.getItem('chat_persona') || '')
  const error = ref(null)
  // 提问时的三个开关。它们按次生效：发出去之后不自动复位 ——
  // 用户打开「联网搜索」通常是想连续追问几轮，每题都要重新点一次才是真的烦。
  const deepThink = ref(false)
  const webSearch = ref(false)
  // 已上传并抽取好的附件（服务端返回 {id, name, chars, preview}）
  const pendingAttachment = ref(null)
  const attachmentBusy = ref(false)
  const attachmentError = ref('')

  // 每个会话一份流式状态 —— 切换会话时不会丢
  const streamStates = ref({}) // { [sid]: { buffer, toolCalls, sources, step, callIndex, abortController } }
  const abortController = ref(null)

  function _ensureStreamState(sid) {
    if (!streamStates.value[sid]) {
      streamStates.value[sid] = {
        buffer: '',
        toolCalls: [],
        sources: null,
        // 当前过程短语（「正在查找相关资料」一类）。它不进对话渲染 —— 唯一消费者是
        // MessageList 跟随流式内容的那个滚动 watcher，时间线本身读的是下面的 `steps`。
        step: null,
        callIndex: 0,
        // 思考内容与计时。「深度思考」关着时三者恒为空 —— 后端不会发 reasoning 帧。
        reasoning: '',
        reasoningStartedAt: null,
        reasoningSeconds: null,
        // 思考与工具调用按发生顺序排成的时间线（见 ChatProcess.vue）。
        steps: [],
        // 用户按下「停止生成」时置位：中止与真正的失败要区别对待
        stoppedByUser: false,
      }
    }
  }

  /**
   * 原地清空一条流的字段。
   *
   * 直接替换整个 `streamStates[sid]` 对象时，若另一条流仍持有旧对象的引用，
   * 那条流的实时文本、工具卡片和引用会一起消失（它一直在往被丢弃的对象里追加）。
   */
  function _resetStreamFields(st) {
    if (!st) return
    st.buffer = ''
    st.toolCalls = []
    st.sources = null
    st.step = null
    st.callIndex = 0
    st.reasoning = ''
    st.reasoningStartedAt = null
    st.reasoningSeconds = null
    st.steps = []
    st.settled = true
  }

  // 计算属性：当前会话的流式数据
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
  /** 上面那条 `step` 的读取方，只有 ChatView 把它转给 MessageList 的滚动 watcher。 */
  const currentStep = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.step || null : null
  })
  const streamReasoning = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.reasoning || '' : ''
  })
  const streamReasoningSeconds = computed(() => {
    const sid = currentSessionId.value
    return sid ? (streamStates.value[sid]?.reasoningSeconds ?? null) : null
  })
  const streamSteps = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.steps || [] : []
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

  /**
   * 开一个新对话：只清空本地当前会话，不创建服务端会话。
   *
   * 立刻创建会留下空会话：用户点一下「新对话」又走开，库里就多一条永远没有消息的
   * 会话；而标题由首轮消息生成，所以它永远等不到标题，侧栏里只剩一排「新对话」。
   * 真正的会话交给 `sendMessage` 在首次发送时创建（游客也走同一条路径）。
   */
  function startNewChat() {
    currentSessionId.value = null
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

  /**
   * 只清本地对话状态，不碰服务端。
   *
   * 身份变化（登录 / 登出）要的正是这个。下面那个破坏性的 `deleteAllSessions()`
   * 只能由用户显式的「清空全部会话」动作触发。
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
   * 永久删除登录用户的全部会话（服务端）。
   *
   * 破坏性操作。绝不能把它当成登录/身份重置的一部分 —— 曾因此在用户登录时
   * 抹掉整个账号的历史（登录标志先翻成 true，请求就是带着凭据发出去的）。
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

  /**
   * 上传附件并抽取文本。
   *
   * 抽取在服务端做（PDF 用 pypdf，DOCX 走手写 OOXML 解析 —— python-docx 未装、依赖是锁定的），
   * 前端只拿到可预览的纯文本与字数。这样浏览器不必引入 PDF 解析库，格式支持也与后端保持一致。
   */
  async function attachFile(file) {
    attachmentBusy.value = true
    attachmentError.value = ''
    try {
      pendingAttachment.value = await chatApi.uploadAttachment(file)
    } catch (e) {
      pendingAttachment.value = null
      attachmentError.value = extractErrorMessage(e, '无法读取该附件')
    } finally {
      attachmentBusy.value = false
    }
  }

  function clearAttachment() {
    pendingAttachment.value = null
    attachmentError.value = ''
  }

  async function sendMessage(content) {
    // 重入保护：同一会话并发发两条消息会互相破坏流式状态
    // （被中止的那条会把仍在追加的对象重置掉）。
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

    // 先捕获会话 ID —— 用户中途切换会话时不会把回答写进别的会话
    const sid = currentSessionId.value
    // 附件只对这一条消息有效，先把引用取出来，随后清空界面上的附件条
    const attachment = pendingAttachment.value

    error.value = null
    isStreaming.value = true
    streamingSessionId.value = sid

    // 初始化该会话的流式状态
    _ensureStreamState(sid)
    const st = streamStates.value[sid]
    st.buffer = ''
    st.toolCalls = []
    st.sources = null
    st.step = null
    st.callIndex = 0
    st.reasoning = ''
    st.reasoningStartedAt = null
    st.reasoningSeconds = null
    st.steps = []
    // 由处理本流的终结分支置位，`finally` 据此判断是否还需要保存半截回答并复位标志。
    st.settled = false
    st.stoppedByUser = false

    // 把用户消息写进已捕获的会话
    if (!messages.value[sid]) messages.value[sid] = []
    messages.value[sid].push({
      role: 'user',
      content,
      attachment_name: attachment?.name || null,
    })
    // 附件是「随这条消息发出」的，发出去就从输入区移除
    pendingAttachment.value = null

    // 中止仍在进行的上一条流
    if (abortController.value) abortController.value.abort()
    abortController.value = new AbortController()
    const signal = abortController.value.signal

    try {
      await chatApi.sendMessage(sid, content, keepContext.value, {
        signal,
        persona: persona.value || undefined,
        useReaderProfile: useReaderProfile.value,
        deepThink: deepThink.value,
        webSearch: webSearch.value,
        attachmentId: attachment?.id || undefined,
        onToken: (data) => {
          // 首个回答 token = 思考结束。停表并锁定时长（服务端的值到达前先用它，
          // 保证「已思考（用时 N 秒）」在流式过程中就显示出来）。
          if (st.reasoningStartedAt != null && st.reasoningSeconds == null) {
            st.reasoningSeconds = Math.max(1, Math.round((Date.now() - st.reasoningStartedAt) / 1000))
          }
          st.buffer += data.text
          // 回答已开始，过程短语作废（`step` 只是滚动跟随的信号，不参与渲染，见上面声明处）
          st.step = null
        },
        onToolResult: (data) => {
          // 匹配该工具名下最近的、仍在 running 的调用。摘要由后端算好随帧下发（单一来源），
          // 前端不存原始 content —— 那是给模型的检索上下文，含内部标记。
          const matches = st.toolCalls.filter((t) => t.tool === data.tool && t.status === 'running')
          const last = matches.length > 0 ? matches[matches.length - 1] : null
          if (last) {
            last.status = 'done'
            last.summary = data.summary || ''
          } else {
            st.toolCalls.push({
              tool: data.tool,
              args: '',
              status: 'done',
              summary: data.summary || '',
              callIndex: -1,
            })
          }
          st.step = { text: '资料已查到，正在整理回答', status: 'done' }
        },
        onSources: (data) => {
          st.sources = data.items || []
        },
        onTitle: (data) => {
          // 标题由模型生成，在 `done` 之前到达。写回列表项即可：页头显示的就是
          // `sessions` 里当前会话的标题，不需要额外的本地状态。
          const target = sessions.value.find((s) => s.id === data.session_id)
          if (target && data.title) target.title = data.title
        },
        onReasoning: (data) => {
          const text = data.text || ''
          if (!text) return
          // 第一片思考到达时开始计时；回答的首个 token 到达时停表（见 onToken）。
          if (st.reasoningStartedAt == null) st.reasoningStartedAt = Date.now()
          st.reasoning += text
          // 思考与工具调用要按发生顺序排进同一条时间线（见 ChatProcess）：
          // 连续的思考分片并成一段，遇到工具调用就另起一段。
          const last = st.steps[st.steps.length - 1]
          if (last && last.type === 'reasoning') last.text += text
          else st.steps.push({ type: 'reasoning', text })
        },
        onToolCall: (data) => {
          st.callIndex = (st.callIndex || 0) + 1
          const entry = {
            tool: data.tool,
            args: data.args,
            status: 'running',
            summary: '',
            callIndex: st.callIndex,
          }
          st.toolCalls.push(entry)
          // 同一个对象同时进两个数组：`toolCalls` 供历史消息回放，`steps` 供时间线
          // 排序。更新走对象引用，两边看到的是同一份状态。
          st.steps.push({ type: 'tool', call: entry })
          st.step = { text: '正在查找相关资料', status: 'running' }
        },
        onDone: (data) => {
          st.settled = true
          const full = data.full_response
          // 思考时长以服务端的值为准：前端按帧计时会受网络抖动影响，
          // 而落库、刷新后显示的都是服务端算的那个。
          if (data.reasoning_seconds != null) st.reasoningSeconds = data.reasoning_seconds
          const completedCalls = st.toolCalls.length > 0 ? [...st.toolCalls] : null
          // 写进已捕获的会话，而不是当前会话。`tools_used` 字段已废弃（前端从不读取，
          // 后端持久化的是结构化 tool_steps）。
          if (!messages.value[sid]) messages.value[sid] = []
          messages.value[sid].push({
            role: 'assistant',
            content: full || st.buffer,
            toolCalls: completedCalls,
            sources: st.sources,
            reasoning: st.reasoning || null,
            reasoning_seconds: st.reasoningSeconds,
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
          // 保存半截回答
          if (st.buffer) {
            if (!messages.value[sid]) messages.value[sid] = []
            messages.value[sid].push({
              role: 'assistant',
              content: st.buffer + '\n\n[响应中断]',
              toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
              sources: st.sources,
            })
          }
          if (abortController.value && abortController.value.signal === signal) {
            error.value = detailText(data.detail) || 'Unknown error'
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
          _resetStreamFields(st)
        },
      })
    } catch (e) {
      st.settled = true
      // 用户按下「停止」不是一次失败：保留已经收到的内容，不把 fetch 的英文
      // 异常文本（`The user aborted a request.`）摆到答案里，也不报错误条。
      const stopped = st.stoppedByUser || e?.name === 'AbortError'
      // 异常路径同样保留半截回答，与 SSE error 分支一致
      if (st.buffer) {
        if (!messages.value[sid]) messages.value[sid] = []
        messages.value[sid].push({
          role: 'assistant',
          content: stopped ? st.buffer + '\n\n[已停止生成]' : st.buffer + '\n\n[响应中断: ' + e.message + ']',
          toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
          sources: st.sources,
        })
      }
      if (abortController.value && abortController.value.signal === signal) {
        if (!stopped) error.value = e.message
        isStreaming.value = false
        streamingSessionId.value = null
        abortController.value = null
      }
      _resetStreamFields(st)
    } finally {
      // 保证界面不会永远停在「流式中」。
      //
      // 回归绊线：这些标志只在 onDone / onError / catch 里复位时，没有终结帧却正常
      // 结束的流（`done` 丢失、代理空闲超时、进程重启）会一直禁用输入框、留着闪烁的
      // 气泡，并把已经收到的半截回答丢掉。这里只碰本流自己的哨兵，绝不会覆盖更新的流。
      if (abortController.value && abortController.value.signal === signal) {
        if (st.buffer && !st.settled) {
          if (!messages.value[sid]) messages.value[sid] = []
          messages.value[sid].push({
            role: 'assistant',
            content: st.buffer + '\n\n[响应未正常结束]',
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

  /**
   * 停止当前这轮生成。
   *
   * 每条消息都会真实调用模型并按成功请求计费，而流式没有超时：一次卡住的流会
   * 让输入区一直禁用，用户只能刷新页面。停止就是中止 fetch，已经收到的部分照常
   * 留在答案里（`catch` 分支负责），并且不当成失败来报错。
   *
   * 这里刻意不清 `abortController`：`catch` 用 `signal` 比对来判断「这条流还是
   * 当前那条」，提前清掉会让界面永远停在流式中。
   */
  function stopStreaming() {
    if (!abortController.value) return false
    const st = streamStates.value[streamingSessionId.value]
    if (st) st.stoppedByUser = true
    abortController.value.abort()
    return true
  }

  // 按会话缓存的原始消息表（`messages`）不对外暴露：消费方一律用
  // `currentMessages`，直接给出整张表等于逼组件自己实现「当前会话」这层约束。
  return {
    sessions,
    currentSessionId,
    isStreaming,
    streamingSessionId,
    streamBuffer,
    toolCalls,
    ragSources,
    currentStep,
    streamReasoning,
    streamReasoningSeconds,
    streamSteps,
    keepContext,
    useReaderProfile,
    deepThink,
    webSearch,
    pendingAttachment,
    attachmentBusy,
    attachmentError,
    attachFile,
    clearAttachment,
    persona,
    error,
    currentMessages,
    startNewChat,
    createSession,
    loadSessions,
    loadHistory,
    deleteSession,
    deleteAllSessions,
    clearLocalSessions,
    sendMessage,
    stopStreaming,
  }
})
