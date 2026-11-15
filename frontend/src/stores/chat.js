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
  // 创建会话也在发送链路里：它是一段 await，期间 isStreaming 还没置位。
  // 单独的重入锁必须覆盖 createSession，否则首条消息会建出两个会话。
  const sendLock = ref(false)
  const streamingSessionId = ref(null)
  const keepContext = ref(true)
  // 读者画像开关与对话历史的保留策略相互独立，可以单独关掉。
  const useReaderProfile = ref(localStorage.getItem('chat_reader_profile') !== 'false')
  // 虚拟馆员人格（Tier 1.4）：持久化，刷新后仍保留选择；
  // 后端遇到未知/过期的键会忽略并退回默认人格。
  const persona = ref(localStorage.getItem('chat_persona') || '')
  const error = ref(null)
  // 错误属于哪一条会话。切换会话后旧会话的错误不应出现在当前会话的横幅里。
  const errorSessionId = ref(null)
  // 历史消息加载中：期间禁用发送，避免慢历史覆盖刚发出的用户消息。
  const historyLoading = ref(false)
  // 提问时的三个开关。它们按次生效：发出去之后不自动复位 ——
  // 用户打开「联网搜索」通常是想连续追问几轮，每题都要重新点一次才是真的烦。
  const deepThink = ref(false)
  const webSearch = ref(false)
  // 后端能力开关：深度学习是否开放、是否支持图片、单条消息附件上限。
  // 默认关闭，等能力端点返回后再决定是否显示入口。
  const capabilities = ref({
    thinking_enabled: false,
    reasoning_effort: null,
    image_input: false,
    max_attachments: 4,
  })
  // 已上传、待随下一条消息发出的附件（服务端返回 {id,name,mime,size,kind,chars,preview}）
  const pendingAttachments = ref([])
  // 正在上传的数量；只要有一个在传就不允许发送，避免消息丢附件。
  const attachmentUploading = ref(0)
  const attachmentBusy = computed(() => attachmentUploading.value > 0)
  const attachmentError = ref('')

  // 每个会话一份流式状态 —— 切换会话时不会丢
  // 字段见 `_ensureStreamState`。
  const streamStates = ref({})
  const abortController = ref(null)

  // 本地消息的稳定 key：服务端消息带 id，而流式产生的消息没有 —— 用下标当 key 会在
  // 插入或删除后把「展开来源」之类的组件状态挂到另一条消息上。
  let localSeq = 0
  let historySeq = 0
  function localMessageId() {
    return `local-${++localSeq}`
  }

  // 按会话缓存的消息表没有上界：长时间使用会让每个逛过的会话都留一份在内存里。
  // 这里按「最近使用」保留有限个（LRU），被挤出的会话在用户回去时重新拉取即可。
  const CACHE_LIMIT = 12
  let cacheOrder = []

  /**
   * 把会话标记为最近使用，并清出超出上限的旧缓存。
   * 正在流式输出的那个会话绝不清理：流持有的是 `streamStates[sid]` 里的对象引用，
     清掉映射后它的实时文本会写进一个再也不会被界面读取的对象。
   */
  function _touchSessionCache(sid) {
    if (!sid) return
    cacheOrder = [sid, ...cacheOrder.filter((id) => id !== sid)]
    for (const id of cacheOrder.slice(CACHE_LIMIT)) {
      if (id === streamingSessionId.value) continue
      delete messages.value[id]
      delete streamStates.value[id]
    }
    cacheOrder = cacheOrder
      .slice(0, CACHE_LIMIT)
      .filter((id) => id === streamingSessionId.value || id in messages.value || id in streamStates.value)
  }

  function _ensureStreamState(sid) {
    if (!streamStates.value[sid]) {
      streamStates.value[sid] = {
        buffer: '',
        toolCalls: [],
        sources: null,
        cards: null,
        callIndex: 0,
        // 思考内容与计时。「深度思考」关着时三者恒为空 —— 后端不会发 reasoning 帧。
        reasoning: '',
        reasoningStartedAt: null,
        reasoningSeconds: null,
        // 思考与工具调用按发生顺序排成的时间线（见 ChatProcess.vue）。
        steps: [],
        // 过程时间线的手动展开态（true / false / null）：null 表示跟随自动层。
        // 纯本地 UI 状态，done 时随消息对象落位（见 onDone），不进任何保存 payload。
        toolStepsOpen: null,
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
    st.cards = null
    st.callIndex = 0
    st.reasoning = ''
    st.reasoningStartedAt = null
    st.reasoningSeconds = null
    st.steps = []
    st.toolStepsOpen = null
    st.settled = true
  }

  /** 把本轮流式时间线快照进本地消息；数组本身复制，步骤对象保持同一份终态。 */
  function _snapshotProcessSteps(st) {
    return st.steps.length > 0 ? [...st.steps] : null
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
  const streamCards = computed(() => {
    const sid = currentSessionId.value
    return sid ? streamStates.value[sid]?.cards || null : null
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
  // 流式过程时间线的手动展开态：null 表示跟随自动层（流式中展开、结束后收起）。
  const streamToolStepsOpen = computed(() => {
    const sid = streamingSessionId.value
    return sid ? (streamStates.value[sid]?.toolStepsOpen ?? null) : null
  })

  /** 流式期间手动展开 / 收起时间线；done 时随消息对象落位（见 onDone）。 */
  function setStreamToolStepsOpen(value) {
    const st = streamStates.value[streamingSessionId.value]
    if (st) st.toolStepsOpen = value
  }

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
   * 中断在途流时把已收到的半截回答固化成一条助手消息。
   *
   * 用户切走或开新对话时，流还在跑：服务端已经落库的内容如果不落到本地消息表，
   * 切回来看到的就只剩自己的提问。
   */
  function _snapshotInterruptedStream() {
    const sid = streamingSessionId.value
    if (!sid) return
    const st = streamStates.value[sid]
    if (!st || st.settled) return
    if (!(st.buffer || st.cards?.length || st.sources?.length || st.toolCalls.length)) return
    if (!messages.value[sid]) messages.value[sid] = []
    messages.value[sid].push({
      clientId: localMessageId(),
      role: 'assistant',
      content: st.buffer ? st.buffer + '\n\n[已停止生成]' : '',
      toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
      process_steps: _snapshotProcessSteps(st),
      sources: st.sources,
      cards: st.cards,
      reasoning: st.reasoning || null,
      reasoning_seconds: st.reasoningSeconds,
      // 手动展开态跟随落位：中断前的手动操作不因重挂丢失（纯本地字段）。
      toolStepsOpen: st.toolStepsOpen,
    })
  }

  function _clearPendingAttachments() {
    pendingAttachments.value = []
    attachmentError.value = ''
  }

  /** 图片预览转成 data URL：消息气泡在会话切换后重新挂载时仍然可用，没有撤销时机问题。 */
  function _imagePreview(file) {
    return new Promise((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
      reader.onerror = () => resolve('')
      reader.readAsDataURL(file)
    })
  }

  /**
   * 开一个新对话：只清空本地当前会话，不创建服务端会话。
   *
   * 立刻创建会留下空会话：用户点一下「新对话」又走开，库里就多一条永远没有消息的
   * 会话；而标题由首轮消息生成，所以它永远等不到标题，侧栏里只剩一排「新对话」。
   * 真正的会话交给 `sendMessage` 在首次发送时创建（游客也走同一条路径）。
   */
  function startNewChat() {
    const streamingSid = streamingSessionId.value
    const leavingSid = currentSessionId.value
    // 流属于当前会话（或没有流在跑）：用户放弃这次生成是合理预期。
    // 先保存已经收到的半截回答，再中止流。`catch`/`finally` 在 identityEpoch
    // 自增后会提前返回；不在这里快照，用户切回原会话会只剩自己的提问，
    // 而服务端其实已经保存了半截回答。
    if (!streamingSid || streamingSid === leavingSid) {
      _snapshotInterruptedStream()
      // 新对话必须中止在途流并复位三标志：只递增 identityEpoch 会让终帧回调全部
      // 提前返回，isStreaming 永远停在 true，输入框从此不可用。
      if (abortController.value) {
        abortController.value.abort()
        abortController.value = null
      }
      isStreaming.value = false
      streamingSessionId.value = null
      identityEpoch += 1
    }
    // 流属于其他会话（other-stream-banner 场景）：新开对话不杀后台生成。
    // 不 abort、不动 isStreaming / streamingSessionId / identityEpoch，让那条流
    // 按自己的终结分支正常收尾（终帧落进它自己的会话）；banner 继续显示。
    currentSessionId.value = null
    // 游客的临时会话 id 也必须作废：只清 currentSessionId 时，下一次上传附件
    // 会取回同一个 guest-id，新对话直接续上上一段消息。
    _guestId = ''
    // 附件只对「接下来这一条消息」有效，新对话不应把上一段对话的文件带过去；
    // 在途上传也要一并作废（专用计数，见 attachmentEpoch 的注释）。
    attachmentEpoch += 1
    _clearPendingAttachments()
    attachmentUploading.value = 0
  }

  const sessionsLoading = ref(false)
  const sessionsError = ref('')
  let sessionsSeq = 0
  let identityEpoch = 0
  // 附件有效期单独计数：开启新对话必须让在途上传作废（结果不能落进新对话的待发列表），
  // 但流属于其他会话时 identityEpoch 不能动 —— 递增会让那条流的终帧回调提前返回，
  // 半截回答落不进消息列表，isStreaming 也永远复位不了。
  let attachmentEpoch = 0

  /** 续聊后把会话移到「今天」并置顶；侧栏按 updated_at 分组，不能只改标题。 */
  function _markSessionUsed(sid) {
    if (!sid || sid.startsWith('guest-')) return
    const target = sessions.value.find((s) => s.id === sid)
    if (!target) return
    target.updated_at = new Date().toISOString()
    sessions.value = [target, ...sessions.value.filter((s) => s.id !== sid)]
  }

  async function loadCapabilities() {
    try {
      const data = await chatApi.getCapabilities()
      capabilities.value = { ...capabilities.value, ...data }
      if (!capabilities.value.thinking_enabled) deepThink.value = false
    } catch {
      // 能力端点不可用时保持默认关闭：不显示深度思考/图片入口，文字对话仍可用。
    }
  }

  async function loadSessions() {
    if (!authStore.isAuthenticated) {
      sessions.value = []
      sessionsLoading.value = false
      sessionsError.value = ''
      return
    }
    const ticket = ++sessionsSeq
    const identity = authStore.user?.id || authStore.user?.username || ''
    sessionsLoading.value = true
    sessionsError.value = ''
    try {
      const data = await chatApi.listSessions()
      // 身份或请求代次变化时丢弃迟到响应：登出后不能把上一位用户的标题写回侧栏。
      if (ticket !== sessionsSeq || identity !== (authStore.user?.id || authStore.user?.username || '')) {
        return
      }
      sessions.value = data
    } catch (e) {
      if (ticket === sessionsSeq) {
        sessionsError.value = extractErrorMessage(e, '会话列表加载失败')
      }
    } finally {
      if (ticket === sessionsSeq) sessionsLoading.value = false
    }
  }

  async function loadHistory(sessionId) {
    if (!authStore.isAuthenticated) {
      currentSessionId.value = sessionId
      return
    }
    _touchSessionCache(sessionId)
    if (messages.value[sessionId]) {
      currentSessionId.value = sessionId
      return
    }
    const ticket = ++historySeq
    currentSessionId.value = sessionId
    historyLoading.value = true
    error.value = null
    errorSessionId.value = null
    try {
      const list = await chatApi.getMessages(sessionId)
      // 用户可能在等待期间切走；旧响应不能再写回，也不能覆盖当前会话。
      if (ticket !== historySeq || currentSessionId.value !== sessionId) return
      messages.value[sessionId] = list
    } catch (e) {
      if (ticket === historySeq) {
        error.value = extractErrorMessage(e, '加载会话历史失败')
        errorSessionId.value = sessionId
      }
    } finally {
      if (ticket === historySeq) historyLoading.value = false
    }
  }

  async function deleteSessions(sessionIds) {
    const ids = [...new Set((sessionIds || []).filter(Boolean))]
    if (!ids.length) return
    if (streamingSessionId.value && ids.includes(streamingSessionId.value) && abortController.value) {
      abortController.value.abort()
      abortController.value = null
      isStreaming.value = false
      streamingSessionId.value = null
    }
    if (authStore.isAuthenticated) {
      await chatApi.deleteSessions(ids)
    }
    sessions.value = sessions.value.filter((s) => !ids.includes(s.id))
    for (const sessionId of ids) {
      delete messages.value[sessionId]
      delete streamStates.value[sessionId]
    }
    if (currentSessionId.value && ids.includes(currentSessionId.value)) {
      currentSessionId.value = sessions.value[0]?.id || null
      if (currentSessionId.value) {
        loadHistory(currentSessionId.value)
      }
    }
  }

  async function deleteSession(sessionId) {
    return deleteSessions([sessionId])
  }

  async function renameSession(sessionId, title) {
    const data = await chatApi.updateSession(sessionId, { title })
    sessions.value = sessions.value.map((session) =>
      session.id === sessionId ? { ...session, ...data } : session,
    )
    return data
  }

  async function pinSessions(sessionIds, pinned) {
    const ids = [...new Set((sessionIds || []).filter(Boolean))]
    if (!ids.length) return
    if (authStore.isAuthenticated) {
      await chatApi.pinSessions(ids, pinned)
    }
    sessions.value = sessions.value.map((session) =>
      ids.includes(session.id) ? { ...session, pinned } : session,
    )
    // 与后端列表同口径：置顶优先，再按更新时间倒序；ISO 字符串可直接比较。
    sessions.value.sort(
      (a, b) =>
        Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) ||
        String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
    )
  }

  /**
   * 只清本地对话状态，不碰服务端。
   *
   * 身份变化（登录 / 登出）要的正是这个。
   */
  function clearLocalSessions() {
    if (abortController.value) {
      abortController.value.abort()
      abortController.value = null
    }
    identityEpoch += 1
    attachmentEpoch += 1
    sessionsSeq += 1
    historySeq += 1
    sessions.value = []
    messages.value = {}
    streamStates.value = {}
    currentSessionId.value = null
    isStreaming.value = false
    streamingSessionId.value = null
    historyLoading.value = false
    sessionsLoading.value = false
    sessionsError.value = ''
    error.value = null
    errorSessionId.value = null
    // 附件是「随下一条消息发出」的短命状态，换号时必须一起清掉。
    // 服务端还会按归属再校验一次，前端清理只负责不让下一位用户看到文件卡片。
    _clearPendingAttachments()
    attachmentUploading.value = 0
    _guestId = ''
  }

  /**
   * 上传多个附件；单个失败不影响其他文件。
   *
   * 抽取在服务端做（PDF 用 pypdf，DOCX 走手写 OOXML 解析 —— python-docx 未装、依赖是锁定的），
   * 图片保留原件并由后端转成模型可读的内容块。前端只拿到元数据与本地预览。
   */
  async function attachFiles(files) {
    const list = Array.from(files || [])
    if (!list.length) return
    // 游客在上传前可能还没有会话：先落一个本地 guest 会话 id，发送时继续使用它。
    if (!authStore.isAuthenticated && !currentSessionId.value) {
      currentSessionId.value = _guestSessionId()
    }
    const ownerSession = authStore.isAuthenticated ? null : currentSessionId.value
    // 附件的生命周期只跟「开启新对话 / 清空会话」绑定，用专用计数，
    // 不受流式回调的 identityEpoch 影响（见 attachmentEpoch 的注释）。
    const attachEpoch = attachmentEpoch
    const limit = capabilities.value.max_attachments || 4
    const free = Math.max(0, limit - pendingAttachments.value.length - attachmentUploading.value)
    if (free <= 0) {
      attachmentError.value = `一条消息最多带 ${limit} 个附件`
      return
    }
    const accepted = list.slice(0, free)
    if (accepted.length < list.length) {
      attachmentError.value = `一条消息最多带 ${limit} 个附件`
    } else {
      attachmentError.value = ''
    }

    attachmentUploading.value += accepted.length
    await Promise.allSettled(
      accepted.map(async (file) => {
        try {
          const data = await chatApi.uploadAttachment(file, ownerSession)
          // 上传期间换号 / 登出 / 新建会话：这份附件已经不属于当前上下文，直接丢弃。
          if (
            attachEpoch !== attachmentEpoch ||
            (!authStore.isAuthenticated && currentSessionId.value !== ownerSession)
          ) {
            return
          }
          if (pendingAttachments.value.some((item) => item.id === data.id)) return
          if (pendingAttachments.value.length >= limit) {
            attachmentError.value = `一条消息最多带 ${limit} 个附件`
            return
          }
          // FileReader 是异步的；读图期间用户可能新建对话或换号，读完必须再核对
          // 一次身份代次，否则这张预览会把上一段对话的附件带进新会话。
          const previewUrl = data.kind === 'image' ? await _imagePreview(file) : ''
          if (
            attachEpoch !== attachmentEpoch ||
            (!authStore.isAuthenticated && currentSessionId.value !== ownerSession)
          ) {
            return
          }
          pendingAttachments.value.push({
            ...data,
            // 图片用本地 data URL 预览，不再从服务端取一遍；发送后由气泡接管。
            previewUrl,
          })
        } catch (e) {
          if (attachEpoch === attachmentEpoch) {
            attachmentError.value = extractErrorMessage(e, `无法读取 ${file.name}`)
          }
        } finally {
          attachmentUploading.value = Math.max(0, attachmentUploading.value - 1)
        }
      }),
    )
  }

  /** 移除一个待发送附件；不传 id 时清空整排。 */
  function clearAttachment(id = null) {
    if (id === null || id === undefined) {
      _clearPendingAttachments()
      return
    }
    const index = pendingAttachments.value.findIndex((item) => item.id === id)
    if (index >= 0) pendingAttachments.value.splice(index, 1)
    attachmentError.value = ''
  }

  function clearAttachmentError() {
    attachmentError.value = ''
  }

  async function sendMessage(content, { onAccepted } = {}) {
    // 重入保护：同一会话并发发两条消息会互相破坏流式状态
    // （被中止的那条会把仍在追加的对象重置掉）。
    // 附件上传中也不允许发送：否则消息会不带附件发出，芯片随后被下一条消息带走。
    if (sendLock.value || isStreaming.value || attachmentBusy.value) {
      return false
    }

    sendLock.value = true
    try {
      if (!currentSessionId.value) {
        await createSession()
      }
    } catch (e) {
      sendLock.value = false
      error.value = extractErrorMessage(e, '创建会话失败')
      errorSessionId.value = null
      return false
    }

    // 先捕获会话 ID 与身份代次：用户中途切换账号/清空会话时，流回调不能
    // 再把消息写回已经被清理的缓存桶。
    const sid = currentSessionId.value
    const epoch = identityEpoch
    _touchSessionCache(sid)
    // 附件只对这一条消息有效，先把引用取出来，随后清空界面上的附件条。
    // 本地预览 URL 交给消息气泡接管，不能在这里撤销。
    const attachments = [...pendingAttachments.value]

    // 错误归属也要一起清：只清 `error` 不清 `errorSessionId` 时，零产出等分支
    // 写入的新错误会挂到上一次出错的旧会话名下，当前会话的横幅反而不显示。
    error.value = null
    errorSessionId.value = null
    isStreaming.value = true
    streamingSessionId.value = sid

    // 初始化该会话的流式状态
    _ensureStreamState(sid)
    const st = streamStates.value[sid]
    _resetStreamFields(st)
    // 由处理本流的终结分支置位，`finally` 据此判断是否还需要保存半截回答并复位标志。
    st.settled = false
    st.stoppedByUser = false

    // 把用户消息写进已捕获的会话
    if (!messages.value[sid]) messages.value[sid] = []
    messages.value[sid].push({
      clientId: localMessageId(),
      role: 'user',
      content,
      attachment_name: attachments.length === 1 ? attachments[0].name : null,
      attachments: attachments.map(({ id, name, mime, size, kind, downloadable, previewUrl }) => ({
        id,
        name,
        mime,
        size,
        kind,
        downloadable,
        // 登录用户的图片可从服务端按 id 取回，消息里不再长期保留一份 base64；
        // 游客没有下载端点，只能保留本地预览。
        previewUrl: downloadable ? '' : previewUrl,
      })),
    })
    // 附件是「随这条消息发出」的，发出去就从输入区移除；预览 URL 由消息接管。
    pendingAttachments.value = []
    attachmentError.value = ''
    // 用户消息已入列，输入框可以安全清空；创建会话失败时不会走到这里。
    onAccepted?.()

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
        attachmentIds: attachments.length ? attachments.map((item) => item.id) : undefined,
        onToken: (data) => {
          // 首个回答 token = 思考结束。停表并锁定时长（服务端的值到达前先用它，
          // 保证「已思考（用时 N 秒）」在流式过程中就显示出来）。
          if (st.reasoningStartedAt != null && st.reasoningSeconds == null) {
            st.reasoningSeconds = Math.max(1, Math.round((Date.now() - st.reasoningStartedAt) / 1000))
          }
          // 服务端帧的 text 字段异常（缺失/非字符串）时不拼进正文，否则会出现字面 "undefined"。
          st.buffer += data.text || ''
        },
        onTokenReset: (data) => {
          // 工具轮的前缀已经显示过；按后端给出的保留长度撤回，避免它进入最终正文。
          const keep = Number(data?.keep_chars)
          if (!Number.isFinite(keep) || keep < 0) return
          const removed = st.buffer.slice(keep)
          st.buffer = st.buffer.slice(0, keep)
          const note = removed.trim()
          if (!note) return
          // 被撤回的正文不直接消失，转成时间线里的轻量条目（type: 'recalled'，
          // 由 ChatProcess 弱化渲染），用户才不会觉得内容凭空丢了。连续撤回合并成
          // 一条，超过 120 字截断 —— 过程条只求有迹可循，不承载全文。
          // 边界：这条目只随本地消息的 process_steps 快照存在，服务端不落库，
          // 刷新后的历史回放不再显示（服务端的 tool_steps 里没有它）。
          const last = st.steps[st.steps.length - 1]
          if (last && last.type === 'recalled') {
            const merged = last.text + note
            last.text = merged.length > 120 ? merged.slice(0, 120) + '…' : merged
          } else {
            st.steps.push({
              type: 'recalled',
              text: note.length > 120 ? note.slice(0, 120) + '…' : note,
            })
          }
        },
        onToolResult: (data) => {
          // 匹配该工具名下最近的、仍在 running 的调用。摘要由后端算好随帧下发（单一来源），
          // 前端不存原始 content —— 那是给模型的检索上下文，含内部标记。
          const matches = st.toolCalls.filter((t) => t.tool === data.tool && t.status === 'running')
          const last = matches.length > 0 ? matches[matches.length - 1] : null
          const status = data.status || 'done'
          if (last) {
            last.status = status
            last.summary = data.summary || ''
          } else {
            const entry = {
              tool: data.tool,
              args: '',
              status,
              summary: data.summary || '',
              callIndex: -1,
            }
            st.toolCalls.push(entry)
            // 防御路径：没有匹配 running 调用的迟到结果也要进时间线，
            // 否则 toolCalls 与 steps 不同步，流式过程条会少一步。
            st.steps.push({ type: 'tool', call: entry })
          }
        },
        onCards: (data) => {
          st.cards = data.items || []
        },
        onSources: (data) => {
          st.sources = data.items || []
        },
        onTitle: (data) => {
          // 标题由模型生成，在 `done` 之前到达。写回列表项即可：页头显示的就是
          // `sessions` 里当前会话的标题，不需要额外的本地状态。
          const target = sessions.value.find((s) => s.id === data.session_id)
          if (target && data.title) target.title = data.title
          _markSessionUsed(sid)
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
          // 本地工具先记 running，由 tool_result 收口；服务端联网工具自带终态与摘要，
          // 不会再有结果帧，这里必须直接采用，否则时间线永远转圈。
          const entry = {
            tool: data.tool,
            args: data.args,
            status: data.status || 'running',
            summary: data.summary || '',
            callIndex: st.callIndex,
          }
          st.toolCalls.push(entry)
          // 同一个对象同时进两个数组：`toolCalls` 供历史消息回放，`steps` 供时间线
          // 排序。更新走对象引用，两边看到的是同一份状态。
          st.steps.push({ type: 'tool', call: entry })
        },
        onDone: (data) => {
          if (epoch !== identityEpoch) return
          _markSessionUsed(sid)
          st.settled = true
          const full = data.full_response
          // 思考时长以服务端的值为准：前端按帧计时会受网络抖动影响，
          // 而落库、刷新后显示的都是服务端算的那个。
          if (data.reasoning_seconds != null) st.reasoningSeconds = data.reasoning_seconds
          const completedCalls = st.toolCalls.length > 0 ? [...st.toolCalls] : null
          // 写进已捕获的会话，而不是当前会话。工具步骤以结构化 `tool_steps`
          // 持久化，前端不读取 `tools_used`。
          const content = full || st.buffer
          if (!content && !completedCalls && !st.cards?.length) {
            // 模型没有返回任何内容（也不是工具轮）：不要往列表里塞一条空气泡。
            // 后端同样不落库零产出的消息，刷新前后都是干净的。
            // 错误必须归属到本会话，否则横幅条件（errorSessionId 匹配当前会话）会把它藏掉。
            error.value = '模型没有返回内容，请重试'
            errorSessionId.value = sid
          } else {
            if (!messages.value[sid]) messages.value[sid] = []
            messages.value[sid].push({
              clientId: localMessageId(),
              role: 'assistant',
              content,
              toolCalls: completedCalls,
              process_steps: _snapshotProcessSteps(st),
              sources: st.sources,
              cards: st.cards,
              reasoning: st.reasoning || null,
              reasoning_seconds: st.reasoningSeconds,
              // 手动展开态随消息落位：流式期间的手动展开 / 收起在重挂后保持，
              // null（未手动干预）则由组件跟随自动层 —— done 后折叠。
              toolStepsOpen: st.toolStepsOpen,
            })
          }
          _resetStreamFields(st)
          if (abortController.value && abortController.value.signal === signal) {
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
        },
        onError: (data) => {
          if (epoch !== identityEpoch) return
          st.settled = true
          // 保存半截回答；工具已经发布的卡片/来源也要跟着落下来，
          // 否则“工具成功、回答失败”时刷新前后会出现两种结果。
          if ((st.buffer || st.cards?.length || st.sources?.length) && messages.value[sid]) {
            messages.value[sid].push({
              clientId: localMessageId(),
              role: 'assistant',
              content: st.buffer ? st.buffer + '\n\n[响应中断]' : '',
              toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
              process_steps: _snapshotProcessSteps(st),
              sources: st.sources,
              cards: st.cards,
              reasoning: st.reasoning || null,
              reasoning_seconds: st.reasoningSeconds,
              // 与 onDone 同口径：手动展开态随消息落位（纯本地字段）。
              toolStepsOpen: st.toolStepsOpen,
            })
          }
          if (abortController.value && abortController.value.signal === signal) {
            error.value = detailText(data.detail) || '生成回答失败，请稍后重试'
            errorSessionId.value = sid
            isStreaming.value = false
            streamingSessionId.value = null
            abortController.value = null
          }
          _resetStreamFields(st)
        },
      })
    } catch (e) {
      if (epoch !== identityEpoch) {
        _resetStreamFields(st)
        return
      }
      st.settled = true
      // 用户按下「停止」不是一次失败：保留已经收到的内容，不把 fetch 的英文
      // 异常文本（`The user aborted a request.`）摆到答案里，也不报错误条。
      const stopped = st.stoppedByUser || e?.name === 'AbortError'
      // 异常路径同样保留半截回答，与 SSE error 分支一致。
      // 中断说明走统一的 extractErrorMessage：原始异常 message 常是英文技术串，
      // 不该持久化进气泡正文。
      if (st.buffer && messages.value[sid]) {
        messages.value[sid].push({
          clientId: localMessageId(),
          role: 'assistant',
          content: stopped
            ? st.buffer + '\n\n[已停止生成]'
            : st.buffer + '\n\n[响应中断: ' + extractErrorMessage(e, '响应中断，请重试') + ']',
          toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
          process_steps: _snapshotProcessSteps(st),
          sources: st.sources,
          cards: st.cards,
          // 与正常结束（onDone）保持同一组字段：用户停止或网络中断时，
          // 已经产生的思考内容与耗时同样是这次回答的一部分，丢掉会让过程时间线凭空消失。
          reasoning: st.reasoning || null,
          reasoning_seconds: st.reasoningSeconds,
          // 手动展开态随消息落位（纯本地字段）。
          toolStepsOpen: st.toolStepsOpen,
        })
      }
      if (abortController.value && abortController.value.signal === signal) {
        if (!stopped) {
          error.value = extractErrorMessage(e, '生成回答失败，请稍后重试')
          errorSessionId.value = sid
        }
        isStreaming.value = false
        streamingSessionId.value = null
        abortController.value = null
      }
      _resetStreamFields(st)
    } finally {
      sendLock.value = false
      if (epoch !== identityEpoch) return
      // 保证界面不会永远停在「流式中」。
      //
      // 回归绊线：这些标志只在 onDone / onError / catch 里复位时，没有终结帧却正常
      // 结束的流（`done` 丢失、代理空闲超时、进程重启）会一直禁用输入框、留着闪烁的
      // 气泡，并把已经收到的半截回答丢掉。这里只碰本流自己的哨兵，绝不会覆盖更新的流。
      if (abortController.value && abortController.value.signal === signal) {
        if (st.buffer && !st.settled && messages.value[sid]) {
          messages.value[sid].push({
            clientId: localMessageId(),
            role: 'assistant',
            content: st.buffer + '\n\n[响应未正常结束]',
            toolCalls: st.toolCalls.length > 0 ? [...st.toolCalls] : null,
            process_steps: _snapshotProcessSteps(st),
            sources: st.sources,
            cards: st.cards,
            reasoning: st.reasoning || null,
            reasoning_seconds: st.reasoningSeconds,
            // 手动展开态随消息落位（纯本地字段）。
            toolStepsOpen: st.toolStepsOpen,
          })
          error.value = error.value || '响应未正常结束，已保留收到的部分内容'
          errorSessionId.value = sid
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
    sessionsLoading,
    sessionsError,
    currentSessionId,
    isStreaming,
    sendLock,
    streamingSessionId,
    streamBuffer,
    toolCalls,
    ragSources,
    streamCards,
    streamReasoning,
    streamReasoningSeconds,
    streamSteps,
    streamToolStepsOpen,
    setStreamToolStepsOpen,
    keepContext,
    useReaderProfile,
    deepThink,
    webSearch,
    capabilities,
    pendingAttachments,
    attachmentUploading,
    attachmentBusy,
    attachmentError,
    attachFiles,
    clearAttachment,
    clearAttachmentError,
    persona,
    error,
    errorSessionId,
    historyLoading,
    currentMessages,
    startNewChat,
    loadCapabilities,
    loadSessions,
    loadHistory,
    deleteSession,
    deleteSessions,
    renameSession,
    pinSessions,
    clearLocalSessions,
    sendMessage,
    stopStreaming,
  }
})
