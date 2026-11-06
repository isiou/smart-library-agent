<script setup>
/**
 * 智能问答页。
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
 * 对话区用暖纸底（`--color-bg`），助手是纯文本、用户消息是白色卡片 + 发丝线
 * （见 `ChatBubble.vue`）。三者层次靠"纸底 / 白卡 / 无框文字"区分，
 * 不靠两种相近的浅灰叠在一起 —— 那样整页只剩一片没有层次的文字。
 * 左侧栏与对话区同色，靠一条发丝线分开。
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
import { extractErrorMessage } from '../api/client'
import { useChatStore } from '../stores/chat'
import { useAuthStore } from '../stores/auth'
import { beijingDateKey } from '../utils/format'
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
  streamCards,
  sessions,
  sessionsLoading,
  sessionsError,
  keepContext,
  useReaderProfile,
  persona,
  error,
  errorSessionId,
  historyLoading,
} = storeToRefs(store)

// 窄屏默认收起（此时它是覆盖式抽屉），宽屏默认展开
const sideOpen = ref(typeof window === 'undefined' || window.innerWidth >= 1024)
const settingsOpen = ref(false)
const settingsRef = ref(null)
const settingsBtnRef = ref(null)
const sideToggleRef = ref(null)
const chatInputRef = ref(null)
const settingsPopRef = ref(null)
const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const showClearAllConfirm = ref(false)
const personaInfo = ref(null)
let desktopMedia = null

/** 跨断点时纠正侧栏形态：窄屏的覆盖式抽屉不能在旋转后盖住对话。 */
function syncSideOpen(event) {
  sideOpen.value = event.matches
}

const currentTitle = computed(() => {
  if (!currentSessionId.value) return '智能问答'
  return sessions.value.find((s) => s.id === currentSessionId.value)?.title || '新对话'
})

/** 会话按时间分组，与常见对话产品的分组方式一致。 */
const groupedSessions = computed(() => {
  const groups = { 今天: [], 昨天: [], 更早: [] }
  for (const s of sessions.value) {
    // 后端按 updated_at 排序；分组也必须用它，否则今天续聊的旧会话会落到「更早」。
    const days = daysAgo(s.updated_at || s.created_at)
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
  const today = beijingDateKey(new Date())
  const then = beijingDateKey(iso)
  if (!then) return 0
  const [ty, tm, td] = today.split('-').map(Number)
  const [ny, nm, nd] = then.split('-').map(Number)
  // 用 UTC 零点做日期差，避免浏览器本地时区或夏令时影响分组。
  return Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(ny, nm - 1, nd)) / 86400000)
}

function showAdminDenied() {
  // 路由守卫把非管理员从管理页弹回时留下的提示：读一次即清。
  try {
    if (sessionStorage.getItem('admin_denied_notice')) {
      sessionStorage.removeItem('admin_denied_notice')
      error.value = '该页面需要管理员权限，已返回智能问答'
      errorSessionId.value = null
    }
  } catch {
    // sessionStorage 不可用（隐私模式等）时静默跳过
  }
}

onMounted(async () => {
  showAdminDenied()
  window.addEventListener('admin-denied', showAdminDenied)
  // 监听必须在第一个 await 之前注册：会话列表请求很慢时用户可能已经切走，
  // onBeforeUnmount 会先执行；之后再加监听会永久留在 document 上。
  document.addEventListener('mousedown', onDocumentMousedown)
  document.addEventListener('keydown', onDocumentKeydown)
  if (typeof window.matchMedia === 'function') {
    desktopMedia = window.matchMedia('(min-width: 1024px)')
    desktopMedia.addEventListener('change', syncSideOpen)
  }
  try {
    await store.loadSessions()
  } catch {
    // 拉取失败不阻塞对话，下次交互时会再拉一次
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocumentMousedown)
  document.removeEventListener('keydown', onDocumentKeydown)
  window.removeEventListener('admin-denied', showAdminDenied)
  desktopMedia?.removeEventListener('change', syncSideOpen)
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

// 浮层是非模态的（不锁背景、Tab 可以走出去），所以不声明 `aria-modal` ——
// 声明了却不真的接住焦点，读屏软件会把背景当成不可用，而键盘用户一按 Tab 就出去了。
// 这里只做两件该做的事：打开时把焦点移进去，关闭时还给触发它的按钮；
// 且只在焦点确实还在浮层里时才归还（点外面关闭时用户已经去了别处）。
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

// 登录/登出后重置本地状态并重新拉取新身份的会话。只清本地：绝不能调用删库的
// deleteAllSessions()，否则每次登录都会把该账号的全部历史删掉一次。
// 监听账号 id 而不只是布尔值：同一标签页里从 A 换成 B 时 isAuthenticated 不会变化。
watch(
  () => `${authStore.isAuthenticated}:${authStore.user?.id || authStore.user?.username || ''}`,
  async () => {
    store.clearLocalSessions()
    await store.loadSessions()
  },
)

// 窄屏会话栏是覆盖式抽屉：打开后把焦点送进第一条会话，关闭时还给触发按钮。
watch(sideOpen, async (open) => {
  if (typeof window === 'undefined' || window.innerWidth >= 1024) return
  if (open) {
    await nextTick()
    const target =
      document.querySelector('.chat-side .row-main') || document.querySelector('.chat-side .new-chat')
    target?.focus({ preventScroll: true })
  } else if (document.querySelector('.chat-side')?.contains(document.activeElement)) {
    sideToggleRef.value?.focus({ preventScroll: true })
  }
})

function clearError() {
  error.value = null
}

async function handleSend(content) {
  await store.sendMessage(content, { onAccepted: () => chatInputRef.value?.clear() })
}

async function selectSession(id) {
  if (window.innerWidth < 1024) sideOpen.value = false
  try {
    await store.loadHistory(id)
  } catch (e) {
    // `loadHistory` 自己的失败已写进 `error`；这里的兜底只拦它没料到的异常。
    error.value = extractErrorMessage(e, '加载会话历史失败')
    errorSessionId.value = null
  }
}

/** 开一个新对话。不预创建服务端会话，真正的会话在首次发送时创建。 */
function newChat() {
  store.startNewChat()
  // 窄屏下侧栏是覆盖式抽屉，留在原地会挡住刚开的新对话输入区。
  if (window.innerWidth < 1024) sideOpen.value = false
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
      // 只进 console 的话，侧栏点删除失败时界面毫无反应，用户只会再点几次。
      error.value = extractErrorMessage(e, '删除会话失败，请稍后重试')
      errorSessionId.value = null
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
    // `deleteAllSessions` 内部已写过一条错误；这里只在异常没带消息时补一条兜底。
    if (!error.value) {
      error.value = extractErrorMessage(e, '清空会话失败，请稍后重试')
      errorSessionId.value = null
    }
  } finally {
    showClearAllConfirm.value = false
  }
}
</script>

<template>
  <div class="chat-page" :class="{ 'side-open': sideOpen }">
    <div class="side-backdrop" :class="{ show: sideOpen }" aria-hidden="true" @click="sideOpen = false"></div>

    <!-- 会话历史 -->
    <aside class="chat-side" aria-label="会话历史" :inert="!sideOpen">
      <div class="side-head">
        <span class="side-title">会话</span>
        <button class="new-chat" type="button" title="开启新对话" @click="newChat">
          <AppIcon name="plus" :size="14" />
          新对话
        </button>
      </div>

      <nav class="side-list">
        <div v-if="sessionsLoading" class="side-status" role="status">
          <AppIcon name="loader" :size="14" />
          正在载入会话…
        </div>
        <div v-else-if="sessionsError" class="side-status error" role="alert">
          <span>{{ sessionsError }}</span>
          <button class="side-retry" type="button" @click="store.loadSessions()">重试</button>
        </div>
        <template v-for="group in groupedSessions" :key="group.label">
          <p class="group-label">{{ group.label }}</p>
          <div
            v-for="s in group.items"
            :key="s.id"
            class="session-row"
            :class="{ active: s.id === currentSessionId, streaming: s.id === streamingSessionId }"
          >
            <button
              type="button"
              class="row-main"
              :title="s.title || '新对话'"
              :aria-current="s.id === currentSessionId ? 'page' : undefined"
              @click="selectSession(s.id)"
            >
              <span class="row-text">{{ s.title || '新对话' }}</span>
            </button>
            <span v-if="s.id === streamingSessionId" class="row-stream" role="status" aria-label="正在生成">
              <AppIcon name="loader" :size="12" />
            </span>
            <button
              type="button"
              class="row-del"
              title="删除会话"
              :aria-label="`删除会话：${s.title || '新对话'}`"
              @click="confirmDelete(s)"
            >
              <AppIcon name="trash2" :size="14" />
            </button>
          </div>
        </template>

        <div v-if="!sessions.length && !sessionsLoading && !sessionsError" class="side-empty">
          <span class="side-empty-icon" aria-hidden="true">
            <AppIcon name="message-circle" :size="18" />
          </span>
          <p class="side-empty-title">
            {{ authStore.isAuthenticated ? '暂无会话' : '登录后可保存历史会话' }}
          </p>
          <p class="side-empty-hint">
            {{ authStore.isAuthenticated ? '从一次提问开始' : '游客对话不会保留' }}
          </p>
        </div>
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
            ref="sideToggleRef"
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
              tabindex="-1"
              aria-label="对话设置"
            >
              <label class="switch-row">
                <span class="switch-text">
                  <span class="switch-name">阅读画像</span>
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
                  <span class="switch-name">对话上下文</span>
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
        :session-id="currentSessionId"
        :messages="currentMessages"
        :is-streaming="isStreaming && streamingSessionId === currentSessionId"
        :history-loading="historyLoading"
        :stream-text="streamBuffer"
        :stream-reasoning="streamReasoning"
        :stream-reasoning-seconds="streamReasoningSeconds"
        :stream-steps="streamSteps"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :stream-cards="streamCards"
        :persona-info="personaInfo"
        @send="handleSend"
      />

      <div
        v-if="error && (!errorSessionId || errorSessionId === currentSessionId)"
        class="error-banner"
        role="alert"
      >
        <span>{{ error }}</span>
        <button class="icon-btn sm" type="button" title="关闭提示" aria-label="关闭提示" @click="clearError">
          <AppIcon name="x" :size="14" />
        </button>
      </div>

      <div
        v-if="isStreaming && streamingSessionId !== currentSessionId"
        class="other-stream-banner"
        role="status"
      >
        <span><AppIcon name="loader" :size="14" /> 另一会话正在生成回答…</span>
        <span class="other-stream-actions">
          <button type="button" class="btn btn-secondary btn-sm" @click="selectSession(streamingSessionId)">
            查看
          </button>
          <button type="button" class="btn btn-ghost btn-sm" @click="store.stopStreaming()">停止</button>
        </span>
      </div>

      <ChatInput
        ref="chatInputRef"
        :disabled="isStreaming || historyLoading || store.sendLock"
        :streaming-here="isStreaming && streamingSessionId === currentSessionId"
        @send="handleSend"
      />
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
      message="确定要删除所有会话记录吗？此操作不可撤销"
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
  /* 移动端地址栏收起/展开时 100vh 不跟着变，输入区会被挤出视口；有 dvh 时优先用。 */
  height: calc(100dvh - var(--navbar-height));
  min-height: 0;
  /* 对话区用暖纸底（不是白色）：助手是纯文本、用户消息是白色卡片，
     两者都靠纸底衬托。规范里页面底永远是纸，白只留给"浮起来的卡片"。 */
  background: var(--color-bg);
  overflow: hidden;
}

/* 会话历史 */
.chat-side {
  display: flex;
  flex-direction: column;
  width: 240px;
  flex-shrink: 0;
  min-height: 0;
  /* 收起时用负外边距滑出，内容不换行；透明度让它像淡出而不是被硬裁掉。
     这里不用 `display: none`，否则没有任何可过渡的中间态。 */
  margin-left: -240px;
  opacity: 0;
  background: var(--color-bg);
  border-right: 1px solid transparent;
  transition:
    margin-left var(--transition-normal),
    opacity var(--transition-normal),
    border-color var(--transition-normal);
}

.chat-page.side-open .chat-side {
  margin-left: 0;
  opacity: 1;
  border-right-color: var(--color-border);
}

.side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-3) var(--space-2);
  flex-shrink: 0;
}

.side-title {
  font-size: var(--text-2xs);
  font-weight: var(--weight-semibold);
  letter-spacing: var(--tracking-label);
  color: var(--color-text-muted);
}

.new-chat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 9px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast),
    border-color var(--transition-fast);
}

.new-chat:hover {
  background: var(--color-primary-light);
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.side-list {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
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
  gap: var(--space-1);
  width: 100%;
  padding: 0 var(--space-2);
  border-radius: var(--radius-md);
  transition: background var(--transition-fast);
}

.session-row:hover {
  background: var(--color-surface-hover);
}

/* 选中态是"白卡片 + 发丝线"，与侧栏导航同一套语言：橙色留给主行动点，
   会话列表里同时出现十几处橙色会让"新对话"按钮失去意义。 */
.session-row.active {
  background: var(--color-surface);
  box-shadow: 0 0 0 1px var(--color-border);
}

.row-main {
  flex: 1;
  min-width: 0;
  padding: 8px 0;
  border: none;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.row-text {
  display: block;
  font-size: var(--text-sm);
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-row.active .row-text {
  color: var(--color-text);
  font-weight: var(--weight-medium);
}

.row-stream {
  display: inline-flex;
  align-items: center;
  color: var(--color-primary-text);
  flex-shrink: 0;
}

/* 删除按钮悬停或键盘聚焦才出现 —— 常驻一排垃圾桶是纯噪音 */
.row-del {
  position: relative;
  display: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  flex-shrink: 0;
  cursor: pointer;
}

.session-row:hover .row-del,
.session-row:focus-within .row-del {
  display: inline-flex;
}

.row-del::before {
  /* 视觉保持 22px，实际命中区扩到 38px，触屏不容易误触相邻会话。 */
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: var(--radius-sm);
}

.row-del:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

/* 触屏没有 hover，删除入口必须常显，否则用户根本不知道会话可以删。 */
@media (hover: none) {
  .session-row .row-del {
    display: inline-flex;
  }
}

.side-status {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.side-status.error {
  flex-wrap: wrap;
  color: var(--color-error-text);
}

.side-retry {
  border: none;
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
  text-decoration: underline;
}

.side-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 0 var(--space-3) var(--space-6);
  text-align: center;
}

.side-empty-icon {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  margin-bottom: 2px;
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
}

.side-empty-title {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.side-empty-hint {
  margin: 0;
  font-size: var(--text-xs);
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
  color: var(--color-error-text);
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
    z-index: var(--z-backdrop);
    background: var(--overlay-bg);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--transition-normal);
  }

  .side-backdrop.show {
    opacity: 1;
    pointer-events: auto;
  }

  .chat-side {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: var(--z-drawer);
    box-shadow: var(--shadow-overlay);
  }
}

@media (prefers-reduced-motion: reduce) {
  .chat-side,
  .side-backdrop {
    transition: none;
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
  font-weight: var(--weight-semibold);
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
  z-index: var(--z-floating);
  width: 272px;
  padding: var(--space-2);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-overlay);
}

/* 打开时焦点落在浮层本体上，真正的焦点环应该由里面的开关与链接自己画出来 */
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
  border-radius: var(--radius-lg);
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
  background: var(--color-primary-strong);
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

/* 横幅是会话列的一部分：必须与消息列、输入框共用同一条列宽。
   贴边（margin: 0 16px）会横跨整个对话区 —— 宽屏下比输入框宽出一倍，
   看起来像另一页的内容掉进来了。左右外边距用与 `.composer-wrap` 同一个
   `max()` 公式：宽屏时正好等于 --chat-column，窄屏时保留 16px 内边距。 */
.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin: 0 max(var(--space-4), calc((100% - var(--chat-column)) / 2)) var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-error-bg);
  color: var(--color-error-text);
  font-size: var(--text-sm);
}

.other-stream-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin: 0 max(var(--space-4), calc((100% - var(--chat-column)) / 2)) var(--space-2);
  padding: 8px var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
}

.other-stream-banner > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.other-stream-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

/* 窄屏页头：服务阶段胶囊在 390px 下会把「新对话」挤出可视区，
   人格菜单也会因为锚在胶囊右侧而左溢。隐藏阶段胶囊，并把菜单固定到视口内。 */
@media (max-width: 767px) {
  .chat-bar {
    gap: var(--space-2);
  }

  :deep(.persona-bar .stage-chip) {
    display: none;
  }

  :deep(.persona-menu) {
    position: fixed;
    top: calc(var(--navbar-height) + 56px);
    left: 12px;
    right: 12px;
    width: auto;
    max-width: none;
    max-height: 60vh;
  }

  .other-stream-banner {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}

@media (max-width: 380px) {
  /* 页头在 320px 下只剩「智…」两个字：标题已由全局导航显示，这里让位给操作按钮。 */
  .session-title {
    display: none;
  }

  .chat-bar {
    padding-inline: var(--space-2);
  }
}
</style>
