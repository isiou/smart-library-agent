<script setup>
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '../stores/chat'
import { useAuthStore } from '../stores/auth'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'
import MemoryPanel from '../components/chat/MemoryPanel.vue'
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
  toolCalls,
  ragSources,
  currentStep,
  sessions,
  keepContext,
  useReaderProfile,
  persona,
  error,
} = storeToRefs(store)

const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const showMemoryPanel = ref(false)
const personaInfo = ref(null)

onMounted(async () => {
  try {
    await store.loadSessions()
  } catch {
    // sessions will load on next interaction
  }
})

// Remember the chosen persona across reloads; the store reads it back at init.
watch(persona, (value) => {
  if (value) localStorage.setItem('chat_persona', value)
  else localStorage.removeItem('chat_persona')
})

watch(useReaderProfile, (value) => {
  localStorage.setItem('chat_reader_profile', String(value))
})

// When auth state changes (login/logout), reset local state and reload the
// sessions that belong to the new identity. Deliberately local-only: calling the
// API-backed deleteAllSessions() here deleted the account's whole history on
// every sign-in.
watch(
  () => authStore.isAuthenticated,
  async () => {
    store.clearLocalSessions()
    try {
      await store.loadSessions()
    } catch {
      // guest mode or network issue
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
  try {
    await store.loadHistory(id)
  } catch (e) {
    console.error('Failed to load history:', e)
  }
}

async function newChat() {
  try {
    await store.createSession()
  } catch (e) {
    console.error('Failed to create session:', e)
  }
}

function togglePreference(key) {
  if (key === 'context') keepContext.value = !keepContext.value
  if (key === 'profile') useReaderProfile.value = !useReaderProfile.value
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

const showClearAllConfirm = ref(false)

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
  <div class="chat-view">
    <div class="chat-main">
      <div class="chat-header">
        <span class="session-title">
          {{
            currentSessionId
              ? sessions.find((s) => s.id === currentSessionId)?.title || '新对话'
              : 'AI 图书馆助手'
          }}
        </span>
        <div class="header-actions">
          <PersonaLifecycleBar v-model="persona" v-model:persona-info="personaInfo" />
          <label class="context-toggle" :title="authStore.isAuthenticated ? (useReaderProfile ? '荐书时可参考你的阅读画像；不会用于无关问题' : '已关闭阅读画像个性化') : '登录后可使用个人阅读画像'">
            <span class="toggle-label">个性化</span>
            <input type="checkbox" :checked="useReaderProfile" :disabled="!authStore.isAuthenticated" @change="togglePreference('profile')" />
            <span class="toggle-slider"></span>
          </label>
          <label class="context-toggle history-toggle" title="保留跨轮对话上下文">
            <span class="toggle-label">上下文</span>
            <input type="checkbox" :checked="keepContext" @change="togglePreference('context')" />
            <span class="toggle-slider"></span>
          </label>
          <button
            v-if="authStore.isAuthenticated"
            class="btn btn-ghost"
            title="长期记忆"
            @click="showMemoryPanel = !showMemoryPanel"
          >
            <AppIcon name="user" :size="16" />
          </button>
          <button
            v-if="currentSessionId"
            class="btn btn-ghost"
            title="删除当前会话"
            @click="
              confirmDelete({
                id: currentSessionId,
                title: sessions.find((s) => s.id === currentSessionId)?.title,
              })
            "
          >
            <AppIcon name="trash2" :size="16" />
          </button>
          <button class="btn btn-secondary" @click="newChat">+ 新对话</button>
        </div>
      </div>

      <MessageList
        :messages="currentMessages"
        :is-streaming="isStreaming && streamingSessionId === currentSessionId"
        :stream-text="streamBuffer"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :current-step="currentStep"
        :persona-info="personaInfo"
        @send="handleSend"
      />

      <div v-if="error" class="error-banner">
        <span>{{ error }}</span>
        <button class="btn btn-ghost" @click="clearError"><AppIcon name="x" :size="14" /></button>
      </div>

      <ChatInput :disabled="isStreaming" @send="handleSend" />
    </div>

    <div class="chat-sidebar">
      <div class="sidebar-header">
        <span>会话列表</span>
        <span class="session-count">{{ sessions.length }}</span>
      </div>
      <div class="session-list">
        <div
          v-for="s in sessions"
          :key="s.id"
          class="session-item"
          :class="{ active: s.id === currentSessionId }"
          @click="selectSession(s.id)"
        >
          <span class="session-item-title">{{ s.title || '新对话' }}</span>
          <button class="btn-delete" title="删除" @click.stop="confirmDelete(s)">×</button>
        </div>
        <div v-if="sessions.length === 0" class="empty-sessions">
          <AppIcon name="message-circle" :size="32" />
          <p>暂无会话，开始新对话吧</p>
        </div>
      </div>
      <div v-if="sessions.length > 0" class="sidebar-footer">
        <button class="btn btn-ghost btn-clear" @click="handleClearAll">清空全部会话</button>
      </div>
    </div>

    <div class="memory-sidebar" :class="{ open: showMemoryPanel }">
      <MemoryPanel @close="showMemoryPanel = false" />
    </div>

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
.chat-view {
  display: flex;
  gap: var(--space-4);
  height: calc(100vh - var(--navbar-height) - var(--space-6) * 2);
}

.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
  border: 1px solid var(--color-border);
}

.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-5);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.session-title {
  font-weight: 600;
  font-size: var(--text-base);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

/* Context toggle switch */
.context-toggle {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  user-select: none;
}

.toggle-label {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  white-space: nowrap;
}

.context-toggle input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  overflow: hidden;
}

.context-toggle:focus-within .toggle-slider {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.context-toggle input:disabled + .toggle-slider {
  opacity: 0.45;
  cursor: not-allowed;
}

.toggle-slider {
  position: relative;
  width: 32px;
  height: 18px;
  border-radius: 9px;
  background: var(--color-border);
  transition: background var(--transition-fast);
}

.toggle-slider::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: white;
  transition: transform var(--transition-fast);
}

.context-toggle input:checked + .toggle-slider {
  background: var(--color-primary);
}

.context-toggle input:checked + .toggle-slider::after {
  transform: translateX(14px);
}

/* Memory sidebar */
.memory-sidebar {
  position: fixed;
  right: 0;
  top: var(--navbar-height);
  bottom: 0;
  width: 320px;
  background: var(--color-surface);
  border-left: 1px solid var(--color-border);
  box-shadow: var(--shadow-lg);
  transform: translateX(100%);
  transition: transform var(--transition-normal);
  z-index: 150;
}

.memory-sidebar.open {
  transform: translateX(0);
}

@media (max-width: 767px) {
  .memory-sidebar {
    width: 100%;
  }
  .toggle-label {
    display: none;
  }
  .chat-header { padding: var(--space-2) var(--space-3); gap: var(--space-2); }
  .header-actions { gap: 4px; }
  .session-title { max-width: 24vw; font-size: var(--text-sm); }
}

.error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px var(--space-4);
  background: var(--color-error-bg);
  color: var(--color-error);
  font-size: var(--text-sm);
  animation: fadeIn var(--transition-fast) ease;
}

.chat-sidebar {
  width: 280px;
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--color-border);
  flex-shrink: 0;
}

.sidebar-header {
  padding: var(--space-3) var(--space-4);
  font-weight: 600;
  font-size: var(--text-sm);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.session-count {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 400;
}

.session-list {
  flex: 1;
  overflow-y: auto;
}

.session-item {
  display: flex;
  align-items: center;
  padding: var(--space-3) var(--space-4);
  cursor: pointer;
  font-size: var(--text-sm);
  border-bottom: 1px solid var(--color-border-light);
  transition: background var(--transition-fast);
}

.session-item:hover {
  background: var(--color-surface-hover);
}

.session-item.active {
  background: var(--color-primary-light);
  border-left: 3px solid var(--color-primary);
}

.session-item-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.btn-delete {
  padding: 2px 8px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: 1.125rem;
  line-height: 1;
  cursor: pointer;
  flex-shrink: 0;
  transition: all var(--transition-fast);
}

.btn-delete:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.sidebar-footer {
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--color-border);
}

.btn-clear {
  width: 100%;
  color: var(--color-error);
  font-size: var(--text-sm);
}

.empty-sessions {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-8) var(--space-4);
  text-align: center;
  color: var(--color-text-muted);
}

.empty-sessions p {
  margin-top: var(--space-3);
  font-size: var(--text-sm);
}

/* ---- Responsive ---- */
@media (max-width: 1023px) {
  .chat-sidebar {
    display: none;
  }
}

@media (max-width: 767px) {
  .chat-view {
    height: calc(100vh - var(--navbar-height) - var(--space-4) * 2);
  }

  .chat-header {
    padding: var(--space-3) var(--space-4);
  }
}
</style>
