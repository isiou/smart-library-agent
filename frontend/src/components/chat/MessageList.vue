<script setup>
/**
 * 消息列表。
 *
 * 唯一不显然的地方是滚动策略：流式回答时自动跟到底部，但用户往上滚去读历史后
 * 就不再抢滚动条 —— 距底部 80px 以内才继续跟随（`followStream`）。
 * 不这么做的话，回答越长越会把用户正在读的那一段顶走。
 */
import { computed, ref, watch, nextTick, onMounted, onUnmounted } from 'vue'
import ChatBubble from './ChatBubble.vue'
import AppIcon from '../common/AppIcon.vue'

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
}

let rafId = null
function scrollToBottom(force = false) {
  cancelAnimationFrame(rafId)
  rafId = requestAnimationFrame(() => {
    rafId = null
    const el = listRef.value
    if (!el) return
    if (force || followStream.value) {
      el.scrollTop = el.scrollHeight
    }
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
  () => nextTick(() => scrollToBottom(true)),
)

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

// 只用一个 watcher 跟随流式内容（正文、工具调用、步骤）
watch(
  () => [props.streamText, props.streamReasoning, props.toolCalls],
  () => {
    if (followStream.value) scrollToBottom(false)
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
})
</script>

<template>
  <div class="message-list" ref="listRef" :aria-busy="isStreaming" @scroll="onScroll">
    <p class="sr-only" aria-live="polite">{{ liveAnnouncement }}</p>
    <div v-if="historyLoading" class="loading-row">
      <div class="loading-avatar">
        <AppIcon name="loader" :size="18" />
      </div>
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
          <button v-for="question in row" :key="question" class="hint-chip" @click="$emit('send', question)">
            {{ question }}
          </button>
        </div>
      </div>
    </div>

    <button
      v-if="visibleMessages.length < messages.length"
      type="button"
      class="load-earlier"
      @click="visibleCount += RENDER_BATCH"
    >
      显示更早的 {{ messages.length - visibleMessages.length }} 条
    </button>

    <ChatBubble v-for="(msg, idx) in visibleMessages" :key="msg.id || msg.clientId || idx" :message="msg" />

    <!-- 已开始流式，但还什么都没收到 -->
    <div v-if="showLoading()" class="loading-row">
      <div class="loading-avatar">
        <AppIcon name="bot" :size="18" />
      </div>
      <div class="loading-dots"><span></span><span></span><span></span></div>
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
</template>

<style scoped>
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4) var(--space-5) var(--space-5);
}

/* 会话列居中，宽度取 --chat-column（与输入区共用同一条列宽）。
   页头是例外 —— 它贴边，不跟这条列宽对齐（见 AGENTS.md §7.3）。 */
.message-list > * {
  width: 100%;
  max-width: var(--chat-column);
  margin-inline: auto;
}

.welcome-orb {
  display: grid;
  place-items: center;
  width: 68px;
  height: 68px;
  margin: 0 auto 18px;
  border-radius: 22px;
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.welcome-eyebrow {
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: 700;
}

/* 加载动画 */
.loading-row {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeIn var(--transition-normal) ease;
}

.loading-avatar {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-full);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-text-muted);
}

/* 三点占位条：与用户气泡、附件卡片同一个软底色 `--color-bg-subtle`。
   对话区是白底，只有软底才和纯文本的回答划清界限（见 AGENTS.md §4）。 */
.loading-dots {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 10px 16px;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-lg);
  border-bottom-left-radius: var(--radius-sm);
}

.loading-dots span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-primary-strong);
  animation: dotWave 1.2s ease-in-out infinite both;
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

@keyframes dotWave {
  0%,
  60%,
  100% {
    transform: translateY(0);
    opacity: 0.4;
  }

  30% {
    transform: translateY(-6px);
    opacity: 1;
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
  padding: clamp(28px, 6vh, 64px) 20px;
}

.welcome-icon {
  color: var(--color-primary-text);
  margin-bottom: 0;
}

.welcome h2 {
  font-size: clamp(28px, 3vw, 36px);
  font-weight: 600;
  color: var(--color-text);
  margin: 10px 0 8px;
}

.welcome p {
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  margin: 0 auto 12px;
  line-height: 1.7;
}

.welcome-hints {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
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
  gap: 8px;
  max-width: 100%;
}

.hint-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  padding: 8px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.5;
  text-align: center;
  overflow-wrap: anywhere;
  cursor: pointer;
  transition: all var(--transition-fast);
}

.hint-chip:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.hint-chip:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
  background: var(--color-primary-light);
}

@media (max-width: 767px) {
  .message-list {
    padding: var(--space-3);
  }

  .welcome h2 {
    font-size: 27px;
  }

  .welcome {
    padding: 28px 8px;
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
  margin: 0 auto var(--space-3);
  padding: 4px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.load-earlier:hover {
  color: var(--color-text);
  border-color: var(--color-text-muted);
}
</style>
