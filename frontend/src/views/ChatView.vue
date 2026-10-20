<script setup>
/**
 * 智能对话页。
 *
 * 布局
 *
 * 路由上声明了 `meta.fullBleed` —— 整块内容区都归对话页使用（见 `AppLayout.vue`）。
 * 普通内容页受 `--content-max` 约束是为了控制正文行长；对话页不受这个约束，
 * 它的可用宽度本身就是产品体验的一部分。
 *
 * 页面内部是两栏：左侧会话历史（可收起），右侧对话区。
 * 历史常驻而不是抽屉 —— 抽屉一打开就盖住对话，而「切换会话」是这一页最高频的动作之一。
 *
 * 底色
 *
 * 对话区是白色，助手是纯文本、用户是浅色气泡（见 `ChatBubble.vue`）。
 * 这里绝不能用 `--color-bg` 当页面底色 —— 那正是用户气泡的颜色，撞色之后
 * 整页只剩一片没有层次的文字。左侧栏用 `--color-bg-subtle` 与对话区分开。
 *
 * 页头
 *
 * 「收起/展开 + 当前会话标题 + 馆员与服务阶段 + 设置」。
 * 收起后页头会多出一个「新对话」图标，不必展开侧栏也能开新对话。
 * 「深度思考 / 联网搜索 / 附件」是提问时的选项，在输入框里；
 * 「个性化 / 上下文」是设置项，收在设置浮层里。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '../stores/chat'
import { useAuthStore } from '../stores/auth'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'
import PersonaLifecycleBar from '../components/chat/PersonaLifecycleBar.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'

const store = useChatStore()
const authStore = useAuthStore()
const {
  currentSessionId,
  currentMessages,
  isStreaming,
  streamingSessionId,
  streamBuffer,
  streamReasoning,
  streamReasoningSeconds,
  streamSteps,
  toolCalls,
  ragSources,
  currentStep,
  sessions,
  keepContext,
  useReaderProfile,
  persona,
  error,
} = storeToRefs(store)

// 窄屏默认收起（此时它是覆盖式抽屉），宽屏默认展开
const sideOpen = ref(typeof window === 'undefined' || window.innerWidth >= 1024)
const settingsOpen = ref(false)
const settingsRef = ref(null)
const settingsBtnRef = ref(null)
const settingsPopRef = ref(null)
const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const showClearAllConfirm = ref(false)
const personaInfo = ref(null)

const currentTitle = computed(() => {
  if (!currentSessionId.value) return 'AI 图书馆助手'
  return sessions.value.find((s) => s.id === currentSessionId.value)?.title || '新对话'
})

/** 会话按时间分组，与常见对话产品的分组方式一致。 */
const groupedSessions = computed(() => {
  const groups = { 今天: [], 昨天: [], 更早: [] }
  for (const s of sessions.value) {
    const days = daysAgo(s.created_at)
    if (days <= 0) groups['今天'].push(s)
    else if (days === 1) groups['昨天'].push(s)
    else groups['更早'].push(s)
  }
  return Object.entries(groups)
    .filter(([, items]) => items.length)
    .map(([label, items]) => ({ label, items }))
})

function daysAgo(iso) {
  if (!iso) return 0
  const then = new Date(iso)
  if (Number.isNaN(then.getTime())) return 0
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  return Math.floor((startOfToday - then) / 86400000)
}

onMounted(async () => {
  try {
    await store.loadSessions()
  } catch {
    // 拉取失败不阻塞对话，下次交互时会再拉一次
  }
  document.addEventListener('mousedown', onDocumentMousedown)
  document.addEventListener('keydown', onDocumentKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocumentMousedown)
  document.removeEventListener('keydown', onDocumentKeydown)
})

/** 点击浮层之外即关闭设置。 */
function onDocumentMousedown(event) {
  if (settingsOpen.value && settingsRef.value && !settingsRef.value.contains(event.target)) {
    settingsOpen.value = false
  }
}

/** Esc 逐层关闭：先设置浮层，再收起侧栏（窄屏）。 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  if (settingsOpen.value) settingsOpen.value = false
  else if (window.innerWidth < 1024) sideOpen.value = false
}

// 浮层声明了 `aria-modal`，那它就得真的把焦点接住：打开时把焦点移进去，
// 关闭时还给触发它的那个按钮 —— 否则读屏用户会被丢回页面顶部。
// 只在焦点确实还在浮层里时才归还：点浮层之外关闭时，用户已经去了别处，
// 这时把焦点抢回按钮反而是干扰。
watch(settingsOpen, (open) => {
  if (open) {
    nextTick(() => settingsPopRef.value?.focus({ preventScroll: true }))
    return
  }
  const pop = settingsPopRef.value
  const hadFocus = pop?.contains(document.activeElement)
  if (hadFocus) settingsBtnRef.value?.focus({ preventScroll: true })
})

// 人格选择要跨刷新保留，store 初始化时会读回这个键
watch(persona, (value) => {
  if (value) localStorage.setItem('chat_persona', value)
  else localStorage.removeItem('chat_persona')
})

// 「个性化」同样是设置一次就不再改的偏好：store 初始化时读回这个键，
// 没有这条 watch 的话它每次刷新都回到默认的开。
watch(useReaderProfile, (value) => {
  localStorage.setItem('chat_reader_profile', value ? 'true' : 'false')
})

// 登录/登出后重置本地状态并重新拉取新身份的会话。只清本地：这里曾调用删库的
// deleteAllSessions()，于是每次登录都把该账号的全部历史删掉一次。
watch(
  () => authStore.isAuthenticated,
  async () => {
    store.clearLocalSessions()
    try {
      await store.loadSessions()
    } catch {
      // 游客态或网络故障，不打断对话
    }
  },
)

function clearError() {
  error.value = null
}

async function handleSend(content) {
  await store.sendMessage(content)
}

async function selectSession(id) {
  if (window.innerWidth < 1024) sideOpen.value = false
  try {
    await store.loadHistory(id)
  } catch (e) {
    console.error('Failed to load history:', e)
  }
}

/** 开一个新对话。不预创建服务端会话，真正的会话在首次发送时创建。 */
function newChat() {
  store.startNewChat()
}

function confirmDelete(session) {
  deletingSessionId.value = session.id
  deletingSessionTitle.value = session.title || '新对话'
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (deletingSessionId.value) {
    try {
      await store.deleteSession(deletingSessionId.value)
    } catch (e) {
      console.error('Failed to delete session:', e)
    }
  }
  showDeleteConfirm.value = false
  deletingSessionId.value = null
}

function handleClearAll() {
  showClearAllConfirm.value = true
}

async function handleClearAllConfirm() {
  try {
    await store.deleteAllSessions()
  } catch (e) {
    console.error('Failed to clear sessions:', e)
  } finally {
    showClearAllConfirm.value = false
  }
}
</script>

<template>
  <div class="chat-page" :class="{ 'side-open': sideOpen }">
    <div v-if="sideOpen" class="side-backdrop" @click="sideOpen = false"></div>

    <!-- 会话历史 -->
    <aside class="chat-side" aria-label="会话历史">
      <div class="side-head">
        <button class="new-chat" type="button" @click="newChat">
          <AppIcon name="plus" :size="16" />
          开启新对话
        </button>
      </div>

      <nav class="side-list">
        <template v-for="group in groupedSessions" :key="group.label">
          <p class="group-label">{{ group.label }}</p>
          <button
            v-for="s in group.items"
            :key="s.id"
            type="button"
            class="session-row"
            :class="{ active: s.id === currentSessionId }"
            :title="s.title || '新对话'"
            @click="selectSession(s.id)"
          >
            <span class="row-text">{{ s.title || '新对话' }}</span>
            <span
              class="row-del"
              role="button"
              tabindex="0"
              title="删除会话"
              aria-label="删除会话"
              @click.stop="confirmDelete(s)"
              @keydown.enter.stop="confirmDelete(s)"
            >
              <AppIcon name="trash2" :size="14" />
            </span>
          </button>
        </template>

        <p v-if="!sessions.length" class="side-empty">
          {{ authStore.isAuthenticated ? '还没有会话' : '登录后可保存历史会话' }}
        </p>
      </nav>

      <div class="side-foot">
        <router-link class="side-link" to="/memory">
          <AppIcon name="target" :size="15" />
          长期记忆
        </router-link>
        <button v-if="sessions.length" class="side-link danger" type="button" @click="handleClearAll">
          <AppIcon name="trash2" :size="15" />
          清空全部会话
        </button>
      </div>
    </aside>

    <!-- 对话区 -->
    <section class="chat-main">
      <header class="chat-bar">
        <div class="bar-left">
          <button
            class="icon-btn"
            type="button"
            :title="sideOpen ? '收起历史' : '展开历史'"
            :aria-label="sideOpen ? '收起历史' : '展开历史'"
            :aria-expanded="sideOpen"
            @click="sideOpen = !sideOpen"
          >
            <AppIcon :name="sideOpen ? 'arrow-left' : 'message-circle'" :size="17" />
          </button>
          <!-- 侧栏收起时把「新对话」提到页头，否则开新对话要先展开侧栏 -->
          <button
            v-if="!sideOpen"
            class="icon-btn"
            type="button"
            title="开启新对话"
            aria-label="开启新对话"
            @click="newChat"
          >
            <AppIcon name="plus" :size="17" />
          </button>
          <h1 class="session-title" :title="currentTitle">{{ currentTitle }}</h1>
        </div>

        <div class="bar-actions">
          <PersonaLifecycleBar v-model="persona" v-model:persona-info="personaInfo" />

          <div ref="settingsRef" class="settings">
            <button
              ref="settingsBtnRef"
              class="icon-btn"
              type="button"
              title="对话设置"
              aria-haspopup="dialog"
              :aria-expanded="settingsOpen"
              @click="settingsOpen = !settingsOpen"
            >
              设置
            </button>
            <div
              v-if="settingsOpen"
              ref="settingsPopRef"
              class="settings-pop"
              role="dialog"
              aria-modal="true"
              tabindex="-1"
              aria-label="对话设置"
            >
              <label class="switch-row">
                <span class="switch-text">
                  <span class="switch-name">个性化</span>
                  <span class="switch-hint">{{
                    authStore.isAuthenticated ? '荐书时参考你的阅读画像' : '登录后可用'
                  }}</span>
                </span>
                <input
                  type="checkbox"
                  :checked="useReaderProfile"
                  :disabled="!authStore.isAuthenticated"
                  @change="useReaderProfile = !useReaderProfile"
                />
                <span class="slider" aria-hidden="true"></span>
              </label>
              <label class="switch-row">
                <span class="switch-text">
                  <span class="switch-name">上下文</span>
                  <span class="switch-hint">保留跨轮对话的上下文</span>
                </span>
                <input type="checkbox" :checked="keepContext" @change="keepContext = !keepContext" />
                <span class="slider" aria-hidden="true"></span>
              </label>
              <router-link class="settings-link" to="/memory" @click="settingsOpen = false">
                <AppIcon name="target" :size="15" />
                管理长期记忆
              </router-link>
            </div>
          </div>
        </div>
      </header>

      <MessageList
        :messages="currentMessages"
        :is-streaming="isStreaming && streamingSessionId === currentSessionId"
        :stream-text="streamBuffer"
        :stream-reasoning="streamReasoning"
        :stream-reasoning-seconds="streamReasoningSeconds"
        :stream-steps="streamSteps"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :current-step="currentStep"
        :persona-info="personaInfo"
        @send="handleSend"
      />

      <div v-if="error" class="error-banner" role="alert">
        <span>{{ error }}</span>
        <button class="icon-btn sm" type="button" title="关闭提示" aria-label="关闭提示" @click="clearError">
          <AppIcon name="x" :size="14" />
        </button>
      </div>

      <ChatInput :disabled="isStreaming" @send="handleSend" />
    </section>

    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除会话"
      :message="`确定要删除「${deletingSessionTitle}」吗？`"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
    <ConfirmDialog
      :show="showClearAllConfirm"
      title="清空全部会话"
      message="确定要删除所有会话记录吗？此操作不可撤销。"
      @confirm="handleClearAllConfirm"
      @cancel="showClearAllConfirm = false"
    />
  </div>
</template>

<style scoped>
.chat-page {
  position: relative;
  display: flex;
  width: 100%;
  height: calc(100vh - var(--navbar-height));
  min-height: 0;
  /* 对话区用白色：助手是纯文本、用户是浅色气泡，两者都靠这块底色衬托。
     这里不能用 `--color-bg` —— 用户气泡用的就是它，撞色后整页没有层次。 */
  background: var(--color-surface);
  overflow: hidden;
}

/* 会话历史 */
.chat-side {
  display: none;
  flex-direction: column;
  width: 240px;
  flex-shrink: 0;
  min-height: 0;
  background: var(--color-bg-subtle);
  border-right: 1px solid var(--color-border-light);
}

.chat-page.side-open .chat-side {
  display: flex;
}

.side-head {
  padding: var(--space-3);
  flex-shrink: 0;
}

.new-chat {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  width: 100%;
  padding: 9px var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.new-chat:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.side-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 0 var(--space-2) var(--space-2);
  scrollbar-width: thin;
  scrollbar-color: var(--color-border) transparent;
}

.group-label {
  margin: var(--space-3) var(--space-2) var(--space-1);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.session-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 8px var(--space-2);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: background var(--transition-fast);
}

.session-row:hover {
  background: var(--color-surface-hover);
}

.session-row.active {
  background: var(--color-primary-light);
}

.row-text {
  flex: 1;
  min-width: 0;
  font-size: var(--text-sm);
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-row.active .row-text {
  color: var(--color-primary);
  font-weight: 600;
}

/* 删除按钮悬停或键盘聚焦才出现 —— 常驻一排垃圾桶是纯噪音 */
.row-del {
  display: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: var(--radius-sm);
  color: var(--color-text-muted);
  flex-shrink: 0;
}

.session-row:hover .row-del,
.session-row:focus-within .row-del {
  display: inline-flex;
}

.row-del:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.side-empty {
  padding: var(--space-6) var(--space-3);
  text-align: center;
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.side-foot {
  flex-shrink: 0;
  padding: var(--space-2);
  border-top: 1px solid var(--color-border-light);
}

.side-link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 8px var(--space-2);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-decoration: none;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.side-link:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.side-link.danger:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

/* 窄屏：历史栏变成覆盖式抽屉 */
.side-backdrop {
  display: none;
}

@media (max-width: 1023px) {
  .side-backdrop {
    display: block;
    position: fixed;
    inset: var(--navbar-height) 0 0 0;
    z-index: 40;
    background: var(--overlay-bg);
  }

  .chat-side {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: 50;
    box-shadow: var(--shadow-overlay);
  }
}

/* 对话区 */
.chat-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
}

.chat-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-shrink: 0;
  /* 页头贴住对话区两侧，不跟消息列对齐。
     跟列对齐会让收起按钮孤零零地飘在距离侧栏几百像素的地方（消息列是居中的），
     看起来像没放好；而且收起/展开按钮本来就该紧挨着它控制的那条侧栏。 */
  padding: var(--space-2) var(--space-4);
}

.bar-left {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.session-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bar-actions {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-shrink: 0;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 32px;
  height: 32px;
  padding: 0 var(--space-2);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  flex-shrink: 0;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.icon-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.icon-btn.sm {
  min-width: 26px;
  height: 26px;
  padding: 0 4px;
}

.icon-btn:focus-visible,
.new-chat:focus-visible,
.session-row:focus-visible,
.side-link:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

/* 设置浮层 */
.settings {
  position: relative;
}

.settings-pop {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 60;
  width: 272px;
  padding: var(--space-2);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-overlay);
}

/* 打开时焦点落在浮层本体上（它是 `aria-modal` 声明的那个容器），
   真正的焦点环应该由里面的开关与链接自己画出来 */
.settings-pop:focus {
  outline: none;
}

.switch-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2);
  border-radius: var(--radius-md);
  cursor: pointer;
}

.switch-row:hover {
  background: var(--color-surface-hover);
}

.switch-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}

.switch-name {
  font-size: var(--text-sm);
  color: var(--color-text);
}

.switch-hint {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

/* 视觉上隐藏原生复选框，但保留键盘可达与读屏语义 */
.switch-row input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.slider {
  position: relative;
  flex-shrink: 0;
  width: 34px;
  height: 20px;
  border-radius: 10px;
  background: var(--color-border);
  transition: background var(--transition-fast);
}

.slider::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--color-thumb);
  box-shadow: var(--shadow-sm);
  transition: transform var(--transition-fast);
}

.switch-row input:checked ~ .slider {
  background: var(--color-primary);
}

.switch-row input:checked ~ .slider::after {
  transform: translateX(14px);
}

.switch-row input:disabled ~ .slider {
  opacity: 0.45;
}

/* 键盘聚焦时把焦点环画在开关本体上。用 `:focus-within` 而不是 `:has()`：
   前者兼容面更广。 */
.switch-row:focus-within .slider {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.settings-link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-1);
  padding: var(--space-2);
  border-top: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-decoration: none;
}

.settings-link:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  /* 与页头一样贴边，不再跟消息列对齐 */
  margin: 0 var(--space-4);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-error-bg);
  color: var(--color-error);
  font-size: var(--text-sm);
}
</style>
