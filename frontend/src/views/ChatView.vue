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
 * 页面是单栏对话区。会话历史、新建与清空都在左侧应用侧栏的「会话」视图里
 * （见 `ChatSessionList.vue`），不再占用对话区的第二列。
 *
 * 会话地址是路由：`/chat` 是新对话，`/chat/:sessionId` 是会话详情。
 * 路由参数负责加载/清空会话；store 的 `currentSessionId` 变化负责把 URL 回写成详情。
 * 首条消息创建会话后只 replace 到详情，不重新挂载本页，也不多出浏览器历史格。
 *
 * 底色
 *
 * 对话区是白色工作区，助手是纯文本、用户消息是浅蓝气泡（见 `ChatBubble.vue`）。
 * 三者层次靠"白色工作区 / 浅蓝气泡 / 无框文字"区分，
 * 不靠两套相近的浅灰叠在一起 —— 那样整页只剩一片没有层次的文字。
 *
 * 页头
 *
 * 「当前会话标题 + 馆员与服务阶段 + 设置」。
 * 「深度思考 / 联网搜索 / 附件」是提问时的选项，在输入框里；
 * 「个性化 / 上下文」是设置项，收在设置浮层里。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '../api/client'
import { useChatStore } from '../stores/chat'
import { useAuthStore } from '../stores/auth'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'
import PersonaLifecycleBar from '../components/chat/PersonaLifecycleBar.vue'
import AppIcon from '../components/common/AppIcon.vue'

const store = useChatStore()
const authStore = useAuthStore()
const route = useRoute()
const router = useRouter()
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
  keepContext,
  useReaderProfile,
  persona,
  error,
  errorSessionId,
  historyLoading,
} = storeToRefs(store)

const settingsOpen = ref(false)
const settingsRef = ref(null)
const settingsBtnRef = ref(null)
const chatInputRef = ref(null)
const settingsPopRef = ref(null)
const personaInfo = ref(null)

// 发送失败时保留上一条提问，错误条上给「重新发送」。附件正文在服务端有 TTL，
// 只在提问的那一轮注入，因此重试只重发文本与当前开关，不重放附件。
const lastSentContent = ref('')
const canRetrySend = ref(false)
const canRetryHistory = computed(
  () =>
    !!error.value &&
    !!errorSessionId.value &&
    errorSessionId.value === currentSessionId.value &&
    !canRetrySend.value,
)

const currentTitle = computed(() => {
  if (!currentSessionId.value) return '智能问答'
  return sessions.value.find((s) => s.id === currentSessionId.value)?.title || '新对话'
})

// 路由是会话归属的唯一入口：/chat = 新对话，/chat/:id = 指定会话。
// 先由路由把 store 切到目标会话，再由 store 的变化把 URL 回写成详情地址，
// 两边都只在「目标与当前不一致」时动作，避免互相触发死循环。
watch(
  () => route.params.sessionId || null,
  async (id) => {
    if (!id) {
      if (currentSessionId.value) store.startNewChat()
      return
    }
    // 游客会话只存在内存里，详情地址没有可恢复的数据；直接回新对话，
    // 避免刷新后留下一个永远空白的 /chat/<id>。保留查询串，?login=1 才能继续拉起登录框。
    if (!authStore.isAuthenticated) {
      router.replace({ path: '/chat', query: route.query })
      return
    }
    const sessionId = String(id)
    if (sessionId === currentSessionId.value) return
    try {
      await store.loadHistory(sessionId)
    } catch (e) {
      error.value = extractErrorMessage(e, '加载会话历史失败')
      errorSessionId.value = null
    }
  },
  { immediate: true },
)

watch(currentSessionId, (id) => {
  const routeId = route.params.sessionId ? String(route.params.sessionId) : ''
  if (id) {
    // 游客会话只存在内存里，不写进 URL；登录用户的会话才暴露详情地址。
    if (!authStore.isAuthenticated) return
    if (routeId !== id) {
      // 首条消息创建会话、删除当前会话后自动选中下一条，都用 replace：
      // 这些不是用户主动切换，不应该在浏览器历史里多出一格。
      router.replace({ name: 'chat', params: { sessionId: id } })
    }
  } else if (routeId) {
    // 登出 / 清空会话 / 删除最后一条后，不能把已经失效的会话 id 留在地址栏。
    router.replace('/chat')
  }
})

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
  store.loadCapabilities().catch(() => {})
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocumentMousedown)
  document.removeEventListener('keydown', onDocumentKeydown)
  window.removeEventListener('admin-denied', showAdminDenied)
})

/** 点击浮层之外即关闭设置。 */
function onDocumentMousedown(event) {
  if (settingsOpen.value && settingsRef.value && !settingsRef.value.contains(event.target)) {
    settingsOpen.value = false
  }
}

/** Esc 关闭设置浮层。窄屏抽屉由 AppLayout 统一处理。 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  if (settingsOpen.value) settingsOpen.value = false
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

function clearError() {
  error.value = null
  canRetrySend.value = false
}

async function handleSend(content) {
  lastSentContent.value = content
  canRetrySend.value = false
  await store.sendMessage(content, { onAccepted: () => chatInputRef.value?.clear() })
  // 只在本轮发送真的留下错误时开放重试；会话切换、历史加载失败等错误不在此列。
  canRetrySend.value =
    !!error.value && (!errorSessionId.value || errorSessionId.value === currentSessionId.value)
}

function retrySend() {
  if (!lastSentContent.value || store.sendLock || isStreaming.value) return
  handleSend(lastSentContent.value)
}

async function retryHistory() {
  if (!currentSessionId.value || historyLoading.value) return
  await store.loadHistory(currentSessionId.value)
}

async function selectSession(id) {
  try {
    await store.loadHistory(id)
  } catch (e) {
    // `loadHistory` 自己的失败已写进 `error`；这里的兜底只拦它没料到的异常。
    error.value = extractErrorMessage(e, '加载会话历史失败')
    errorSessionId.value = null
  }
}
</script>

<template>
  <div class="chat-page">
    <!-- 对话区 -->
    <section class="chat-main">
      <header class="chat-bar">
        <div class="bar-left">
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
        <div class="error-actions">
          <button
            v-if="canRetrySend"
            class="btn btn-ghost btn-sm error-retry"
            type="button"
            title="重新发送上一条提问（附件不会重发）"
            @click="retrySend"
          >
            重新发送
          </button>
          <button
            v-else-if="canRetryHistory"
            class="btn btn-ghost btn-sm error-retry"
            type="button"
            title="重新加载当前会话历史"
            @click="retryHistory"
          >
            重新加载
          </button>
          <button
            class="icon-btn sm"
            type="button"
            title="关闭提示"
            aria-label="关闭提示"
            @click="clearError"
          >
            <AppIcon name="x" :size="14" />
          </button>
        </div>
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
        :disabled="historyLoading"
        :streaming-here="isStreaming && streamingSessionId === currentSessionId"
        @send="handleSend"
      />
    </section>
  </div>
</template>

<style scoped>
.chat-page {
  position: relative;
  display: flex;
  width: 100%;
  /* 桌面端没有顶栏，对话页占满视口；窄屏顶栏仍在，见下方媒体查询。 */
  height: 100vh;
  height: 100dvh;
  min-height: 0;
  /* 对话区是白色工作区的延伸：整块白底，不再用灰底托白卡。
     助手是纯文本，用户消息是浅蓝气泡，层次由气泡与发丝线承担。 */
  background: var(--color-surface);
  overflow: hidden;
}

@media (max-width: 1023px) {
  .chat-page {
    /* 移动端地址栏收起/展开时 100vh 不跟着变，输入区会被挤出视口；有 dvh 时优先用。 */
    height: calc(100vh - var(--navbar-height));
    height: calc(100dvh - var(--navbar-height));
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
  /* 页头与侧栏品牌同高；桌面端没有顶栏，它就是工作区最上层。 */
  min-height: var(--navbar-height);
  padding: 0 var(--space-4);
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

.icon-btn:focus-visible {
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

.switch-row:hover:has(input:not(:disabled)) {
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

.error-actions {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-shrink: 0;
}

.error-retry {
  color: inherit;
  border-color: currentColor;
  height: 28px;
  font-size: var(--text-xs);
}

.other-stream-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin: 0 max(var(--space-4), calc((100% - var(--chat-column)) / 2)) var(--space-2);
  padding: var(--space-2) var(--space-3);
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
  gap: var(--space-1);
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
