<script setup>
/**
 * 消息列表。
 *
 * 唯一不显然的地方是滚动策略：流式回答时自动跟到底部，但用户往上滚去读历史后
 * 就不再抢滚动条 —— 距底部 80px 以内才继续跟随（`followStream`）。
 * 不这么做的话，回答越长越会把用户正在读的那一段顶走。
 *
 * 自动跟随滚动是功能，不是动效：减少动态效果时只是不再「自动」跟随、跳转也不再
 * 平滑滚（见 `motion.scrollBehavior()`），手动滚动、点击目录跳转、用户发消息后的
 * 强制到底都照常工作，绝不把整个滚动关掉。
 */
import { computed, ref, watch, nextTick, onMounted, onUnmounted } from 'vue'
import ChatBubble from './ChatBubble.vue'
import AppIcon from '../common/AppIcon.vue'
import * as motion from '../../utils/motion'

// 减少动态效果判定统一走 `utils/motion.js`。
const prefersReducedMotion = motion.prefersReducedMotion

defineEmits(['send'])

const props = defineProps({
  sessionId: { type: String, default: null },
  messages: { type: Array, default: () => [] },
  isStreaming: { type: Boolean, default: false },
  historyLoading: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  streamReasoning: { type: String, default: '' },
  streamReasoningSeconds: { type: Number, default: null },
  streamSteps: { type: Array, default: () => [] },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  streamCards: { type: Array, default: null },
  personaInfo: { type: Object, default: null },
})

const listRef = ref(null)

// 长会话打开时先只渲染最近 50 条；更早的内容按需分批展开。
const RENDER_BATCH = 50
const visibleCount = ref(RENDER_BATCH)
const visibleMessages = computed(() => props.messages.slice(-visibleCount.value))
watch(
  () => props.messages[0]?.id || props.messages[0]?.clientId || '',
  () => {
    visibleCount.value = RENDER_BATCH
  },
)

// 右侧对话目录：只列用户提问，作为长会话的快速跳转锚点。
const outlineListRef = ref(null)
const activeAnchor = ref('')
const outlineOpen = ref(false)

function onOutlineFocusOut(event) {
  if (!event.currentTarget.contains(event.relatedTarget)) outlineOpen.value = false
}

function messageAnchor(message) {
  if (!message) return ''
  if (message.id !== null && message.id !== undefined) return `id-${message.id}`
  if (message.clientId) return `client-${message.clientId}`
  return ''
}

function outlineLabel(message) {
  const text = String(message?.content || '')
    .replace(/\s+/g, ' ')
    .trim()
  if (text) return text.length > 42 ? `${text.slice(0, 42)}…` : text
  const attachmentName = message?.attachments?.[0]?.name || message?.attachment_name
  if (attachmentName) {
    const extra = message.attachments?.length > 1 ? ` 等 ${message.attachments.length} 个文件` : ''
    return `附件：${attachmentName}${extra}`
  }
  return '（空提问）'
}

const outlineItems = computed(() =>
  props.messages
    .filter((message) => message.role === 'user')
    .map((message) => ({ anchor: messageAnchor(message), label: outlineLabel(message) }))
    .filter((item) => item.anchor),
)

let outlineRaf = null
function scheduleActiveOutline() {
  if (outlineRaf !== null) return
  outlineRaf = requestAnimationFrame(() => {
    outlineRaf = null
    updateActiveOutline()
  })
}

function updateActiveOutline() {
  const list = listRef.value
  if (!list) return
  const nodes = [...list.querySelectorAll('[data-message-anchor]')]
  if (!nodes.length) {
    activeAnchor.value = ''
    return
  }
  // 停在底部时，最后一条用户提问可能已经在视口上方很远（回答很长）；图片、
  // 表格等异步布局也可能让滚动条离底部差几十像素。此时仍应高亮最后一条提问，
  // 而不是倒数第二条。阈值比 followStream 的 80px 略宽，覆盖布局抖动。
  const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight <= 120
  if (atBottom) {
    activeAnchor.value = nodes[nodes.length - 1].dataset.messageAnchor || ''
    return
  }
  const threshold = list.getBoundingClientRect().top + 72
  let current = nodes[0].dataset.messageAnchor || ''
  for (const node of nodes) {
    if (node.getBoundingClientRect().top <= threshold) {
      current = node.dataset.messageAnchor || current
    } else {
      break
    }
  }
  activeAnchor.value = current
}

function scrollActiveOutlineIntoView() {
  const container = outlineListRef.value
  const active = container?.querySelector('.outline-item.active')
  if (!container || !active) return
  const box = container.getBoundingClientRect()
  const item = active.getBoundingClientRect()
  if (item.top < box.top) container.scrollTop -= box.top - item.top
  else if (item.bottom > box.bottom) container.scrollTop += item.bottom - box.bottom
}

function jumpToMessage(anchor) {
  const index = props.messages.findIndex((message) => messageAnchor(message) === anchor)
  if (index < 0) return
  const required = props.messages.length - index
  if (required > visibleCount.value) {
    visibleCount.value = Math.min(props.messages.length, Math.ceil(required / RENDER_BATCH) * RENDER_BATCH)
  }
  activeAnchor.value = anchor
  // 跳转后不要被后续流式 token 再次拽回底部。
  followStream.value = false
  nextTick(() => {
    const target = listRef.value?.querySelector(`[data-message-anchor="${anchor}"]`)
    if (!target) return
    target.scrollIntoView({ behavior: motion.scrollBehavior(), block: 'start', inline: 'nearest' })
  })
}

watch(activeAnchor, async () => {
  await nextTick()
  scrollActiveOutlineIntoView()
})

watch(outlineOpen, async (open) => {
  if (!open) return
  await nextTick()
  scrollActiveOutlineIntoView()
})

/**
 * 展开更早的消息：新内容从顶部插入，按插入前后的 scrollHeight 差值补偿 scrollTop，
 * 否则正在读的那条气泡会被整体顶走。补偿只改滚动位置，不碰 followStream ——
 * 用户当前在上滑位置时，既有「不抢滚动」的预期不受影响。
 */
function loadEarlier() {
  const before = listRef.value?.scrollHeight || 0
  visibleCount.value += RENDER_BATCH
  nextTick(() => {
    const el = listRef.value
    if (!el) return
    const delta = el.scrollHeight - before
    if (delta > 0) el.scrollTop += delta
    scheduleActiveOutline()
  })
}

const suggestedQuestions = ref([])
const SUGGESTION_COUNT = 4
const SUGGESTIONS = {
  xiaojia: [
    '如何按索书号找到一本书的具体架位？',
    '帮我检索近三年出版的人工智能入门书',
    '图书馆的借阅期限和续借规则是什么？',
    '校外访问电子资源需要怎样登录？',
    '帮我找一本适合入门的数据分析教材',
    '图书馆最近有哪些讲座或阅读活动？',
    '如何预约研讨室？',
    '论文写作可以使用哪些数据库？',
  ],
  jiashu: [
    '我最近读不进去，推荐一本轻松但有内容的书',
    '陪我拆解《小王子》里最打动人的一段',
    '怎样把读后的感受整理成一篇读书笔记？',
    '给我一个每天 20 分钟的阅读计划',
    '推荐一本适合通勤时读的短篇集',
    '怎样做读书摘录而不变成抄书？',
    '读完一本书后，怎样和别人讨论？',
    '这本书的主线是什么，值得继续读吗？',
  ],
  nanyang: [
    '我研究数字人文，如何把选题缩小到可执行？',
    '如何检索生成式人工智能对高等教育的影响？',
    '帮我梳理一份文献综述的结构提纲',
    '怎样判断一篇论文是否适合作为核心文献？',
    '推荐几个适合我研究方向的数据库',
    '如何从特藏文献中找到研究切口？',
    '帮我设计一个研究问题的检索式',
    '如何整理某一研究热点的时间线？',
  ],
}

/** 每次进入空白对话或切换馆员时，从清单里随机取几条，避免欢迎页永远相同。 */
function pickSuggestions(key) {
  const pool = SUGGESTIONS[key] || SUGGESTIONS.xiaojia
  const shuffled = [...pool]
  for (let i = shuffled.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]]
  }
  suggestedQuestions.value = shuffled.slice(0, SUGGESTION_COUNT)
}

// 每行固定两个，保留胶囊按文字自适应宽度的原始 flex-wrap 观感。
const suggestionRows = computed(() => {
  const rows = []
  for (let i = 0; i < suggestedQuestions.value.length; i += 2) {
    rows.push(suggestedQuestions.value.slice(i, i + 2))
  }
  return rows
})

watch(
  () => props.personaInfo?.key,
  (key, previous) => {
    if (key && key !== previous) pickSuggestions(key)
  },
)

watch(
  () => props.messages.length,
  (length, previous) => {
    if (length === 0 && previous > 0) pickSuggestions(props.personaInfo?.key)
  },
)

const showLoading = () =>
  props.isStreaming && !props.streamText && props.toolCalls.length === 0 && !props.streamReasoning

// followStream 表达用户意图：true = 跟随流式输出，false = 用户上滚去读历史
const followStream = ref(true)

function onScroll() {
  const el = listRef.value
  if (!el) return
  const dist = el.scrollHeight - el.scrollTop - el.clientHeight
  followStream.value = dist < 80
  scheduleActiveOutline()
}

let rafId = null
function scrollToBottom(force = false) {
  cancelAnimationFrame(rafId)
  if (force) followStream.value = true
  rafId = requestAnimationFrame(() => {
    rafId = null
    const el = listRef.value
    if (!el) return
    if (force || followStream.value) {
      el.scrollTop = el.scrollHeight
    }
    scheduleActiveOutline()
  })
}

// 消息数变化：用户消息与切换会话必须强制到底，助手回答追加则尊重 followStream
watch(
  () => props.messages.length,
  (newLen, oldLen) => {
    const appended = newLen === (oldLen || 0) + 1
    const last = props.messages[newLen - 1]
    const force = !appended || last?.role === 'user'
    nextTick(() => scrollToBottom(force))
  },
)

// 切换会话时消息数可能恰好相同，不能只靠长度判断：直接按会话 id 强制回到底部。
watch(
  () => props.sessionId,
  () => {
    activeAnchor.value = ''
    nextTick(() => scrollToBottom(true))
  },
)

watch(visibleCount, () => nextTick(scheduleActiveOutline))

// 流式回答只在开始/结束时播报，不把每个 token 都送进读屏。
const liveAnnouncement = ref('')
let wasStreaming = false
watch(
  () => props.isStreaming,
  (value) => {
    if (value) liveAnnouncement.value = '正在生成回答'
    else if (wasStreaming) liveAnnouncement.value = '回答已完成'
    wasStreaming = value
  },
)

// 只用一个 watcher 跟随流式内容（正文、工具调用、步骤）。减少动态效果时不再
// 自动把视口拽到底，由用户自己滚动；其余滚动入口（发消息、切会话、点目录）不受影响。
watch(
  () => [props.streamText, props.streamReasoning, props.toolCalls],
  () => {
    if (followStream.value && !prefersReducedMotion()) scrollToBottom(false)
  },
  { deep: true },
)

onMounted(() => {
  pickSuggestions(props.personaInfo?.key)
  if (props.messages.length > 0) {
    nextTick(() => scrollToBottom(true))
  }
})

onUnmounted(() => {
  cancelAnimationFrame(rafId)
  if (outlineRaf !== null) cancelAnimationFrame(outlineRaf)
})
</script>

<template>
  <div class="message-shell">
    <div class="message-list" ref="listRef" :aria-busy="isStreaming" @scroll="onScroll">
      <p class="sr-only" aria-live="polite">{{ liveAnnouncement }}</p>
      <div v-if="historyLoading" class="loading-row">
        <span class="muted small">正在读取会话…</span>
      </div>

      <div v-if="messages.length === 0 && !isStreaming && !historyLoading" class="welcome">
        <div class="welcome-orb">
          <AppIcon :name="personaInfo?.avatar || 'bot'" :size="34" class="welcome-icon" />
        </div>
        <span class="welcome-eyebrow">{{ personaInfo?.tagline || '图书馆服务' }}</span>
        <h2>{{ personaInfo?.name || '虚拟馆员' }}</h2>
        <p>{{ personaInfo?.greeting || '可以问我关于图书检索、馆藏位置、规章制度与阅读推荐的问题。' }}</p>
        <div class="welcome-hints">
          <div v-for="(row, rowIndex) in suggestionRows" :key="rowIndex" class="hint-row">
            <button
              v-for="question in row"
              :key="question"
              class="hint-chip"
              type="button"
              @click="$emit('send', question)"
            >
              {{ question }}
            </button>
          </div>
        </div>
      </div>

      <button
        v-if="visibleMessages.length < messages.length"
        type="button"
        class="load-earlier"
        @click="loadEarlier"
      >
        显示更早的 {{ messages.length - visibleMessages.length }} 条
      </button>

      <ChatBubble
        v-for="(msg, idx) in visibleMessages"
        :key="msg.id || msg.clientId || idx"
        :message="msg"
        :form-active="idx === visibleMessages.length - 1 && !isStreaming"
        :data-message-anchor="msg.role === 'user' ? messageAnchor(msg) : undefined"
      />

      <!-- 已开始流式，但还什么都没收到 -->
      <div v-if="showLoading()" class="loading-row">
        <div class="loading-dots" role="status" aria-label="正在生成回答">
          <span></span><span></span><span></span>
        </div>
      </div>

      <div v-if="isStreaming && !showLoading()">
        <ChatBubble
          :message="{ role: 'assistant', content: '' }"
          :is-streaming="true"
          :stream-text="streamText"
          :stream-reasoning-seconds="streamReasoningSeconds"
          :stream-steps="streamSteps"
          :tool-calls="toolCalls"
          :rag-sources="ragSources"
          :stream-cards="streamCards"
        />
      </div>
    </div>

    <div
      v-if="outlineItems.length > 1"
      class="outline-dock"
      :class="{ 'is-open': outlineOpen }"
      @mouseenter="outlineOpen = true"
      @mouseleave="outlineOpen = false"
      @focusin="outlineOpen = true"
      @focusout="onOutlineFocusOut"
    >
      <!-- 纯装饰轨：aria-hidden 元素不挂交互，展开由外层 dock 的 mouseenter/focusin 覆盖 -->
      <nav class="outline-rail" aria-hidden="true">
        <span
          v-for="item in outlineItems"
          :key="item.anchor"
          class="rail-mark"
          :class="{ active: item.anchor === activeAnchor }"
        ></span>
      </nav>

      <nav class="outline-panel" aria-label="对话目录">
        <div ref="outlineListRef" class="outline-items">
          <button
            v-for="item in outlineItems"
            :key="item.anchor"
            type="button"
            class="outline-item"
            :class="{ active: item.anchor === activeAnchor }"
            :aria-current="item.anchor === activeAnchor ? 'true' : undefined"
            :title="item.label"
            @click="jumpToMessage(item.anchor)"
          >
            <span class="outline-text">{{ item.label }}</span>
            <span class="outline-mark" aria-hidden="true"></span>
          </button>
        </div>
      </nav>
    </div>
  </div>
</template>

<style scoped>
.message-shell {
  position: relative;
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
}

.message-list {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: var(--space-4) var(--space-5) var(--space-5);
  scrollbar-width: none;
}

.message-list::-webkit-scrollbar {
  display: none;
}

/* 会话列居中，宽度取 --chat-column（与输入区共用同一条列宽）。
   页头是例外 —— 它贴边，不跟这条列宽对齐（见 AGENTS.md §7.1）。 */
.message-list > * {
  width: 100%;
  max-width: var(--chat-column);
  margin-inline: auto;
}

.message-list :deep([data-message-anchor]) {
  scroll-margin-top: 16px;
}

/* 右侧对话目录：默认只留一条横线标记轨，悬停/聚焦后向左展开为目录卡。
   dock 占一条窄栏，避免与消息列表的滚动条重叠。 */
.outline-dock {
  position: relative;
  flex: 0 0 36px;
  min-height: 0;
}

/* 收起时只保留横线标记轨；展开卡片是独立图层，靠透明度与轻微右移渐变，
   不再做宽度动画，避免内容被硬拉开。 */
.outline-rail {
  position: absolute;
  top: 50%;
  right: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  width: 34px;
  max-height: calc(100% - 40px);
  overflow-y: auto;
  scrollbar-width: none;
  transform: translateY(-50%);
  cursor: pointer;
}

.outline-rail::-webkit-scrollbar {
  display: none;
}

.rail-mark {
  flex: 0 0 auto;
  width: 12px;
  height: 2px;
  border-radius: var(--radius-full);
  background: var(--color-border);
  transition:
    width var(--transition-fast),
    background-color var(--transition-fast);
}

.rail-mark.active {
  width: 16px;
  background: var(--color-primary);
}

.outline-panel {
  position: absolute;
  top: 50%;
  right: 0;
  z-index: 2;
  display: flex;
  flex-direction: column;
  width: 216px;
  max-height: calc(100% - 40px);
  padding: var(--space-2);
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
  opacity: 0;
  pointer-events: none;
  transform: translate(8px, -50%);
  transition:
    opacity 240ms ease,
    transform var(--duration-slow) var(--ease-enter);
}

.outline-dock.is-open .outline-panel {
  opacity: 1;
  pointer-events: auto;
  transform: translate(0, -50%);
}

.outline-items {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: none;
}

.outline-items::-webkit-scrollbar {
  display: none;
}

.outline-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 7px 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.4;
  text-align: left;
  cursor: pointer;
}

.outline-item:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.outline-item.active {
  color: var(--color-primary-text);
  font-weight: var(--weight-semibold);
}

.outline-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.outline-mark {
  flex: 0 0 auto;
  width: 12px;
  height: 2px;
  border-radius: var(--radius-full);
  background: var(--color-border);
}

.outline-item.active .outline-mark {
  width: 16px;
  background: var(--color-primary);
}

@media (max-width: 1100px) {
  .outline-dock {
    display: none;
  }
}

.welcome-orb {
  display: grid;
  place-items: center;
  width: 68px;
  height: 68px;
  margin: 0 auto 18px;
  border-radius: var(--radius-xl);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.welcome-eyebrow {
  color: var(--color-primary-text);
  font-size: var(--text-2xs);
  font-weight: var(--weight-semibold);
  letter-spacing: var(--tracking-label);
}

/* 加载动画 */
.loading-row {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeIn var(--transition-normal);
}

/* 等待态只留三点呼吸，不加头像、不套气泡底：与参考图一致，
   读者看到的是「回答还在路上」，而不是另一个带图标的气泡。 */
.loading-dots {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 10px 2px;
}

.loading-dots span {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-text-muted);
  /* 等待波动是循环类环境动画，走 ambient 档（见 style.css 动效节奏）。 */
  animation: dotPulse var(--duration-ambient) ease-in-out infinite both;
}

.loading-dots span:nth-child(1) {
  animation-delay: -0.3s;
}

.loading-dots span:nth-child(2) {
  animation-delay: -0.15s;
}

.loading-dots span:nth-child(3) {
  animation-delay: 0s;
}

@keyframes dotPulse {
  0%,
  60%,
  100% {
    opacity: 0.25;
    transform: scale(0.8);
  }

  30% {
    opacity: 0.95;
    transform: scale(1);
  }
}

.welcome {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  width: 100%;
  max-width: 760px;
  min-height: 100%;
  margin: auto;
  padding: clamp(var(--space-7), 6vh, 64px) var(--space-5);
}

.welcome-icon {
  color: var(--color-primary-text);
  margin-bottom: 0;
}

/* 欢迎区是对话页的"封面"：标题按 display 处理 —— 400 字重 + 大字号，
   靠尺寸和留白立起来，而不是靠加粗。 */
.welcome h2 {
  font-size: var(--text-display-lg);
  font-weight: var(--weight-regular);
  color: var(--color-text);
  line-height: 1.15;
  margin: var(--space-2) 0 var(--space-3);
}

.welcome p {
  color: var(--color-text-muted);
  font-size: var(--text-base);
  max-width: 46ch;
  margin: 0 auto var(--space-6);
  line-height: var(--leading-loose);
}

.welcome-hints {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  max-width: 100%;
  margin: 4px auto 0;
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.hint-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  max-width: 100%;
}

.hint-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  padding: 8px 14px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  text-align: center;
  overflow-wrap: anywhere;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.hint-chip:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.hint-chip:hover {
  border-color: transparent;
  color: var(--color-primary-text);
  background: var(--color-primary-light);
}

@media (max-width: 767px) {
  .message-list {
    padding: var(--space-3);
  }

  .welcome h2 {
    font-size: var(--text-display-md);
  }

  .welcome {
    padding: var(--space-7) var(--space-2);
  }

  .welcome-hints {
    gap: 6px;
  }

  .hint-row {
    gap: 6px;
  }

  .hint-chip {
    padding: 7px 11px;
    font-size: var(--text-xs);
  }
}

.load-earlier {
  align-self: center;
  width: fit-content;
  margin: 0 auto var(--space-3);
  padding: 4px 12px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.load-earlier:hover {
  color: var(--color-text);
  background: var(--color-inset);
}
</style>
