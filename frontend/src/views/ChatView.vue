<script setup>
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '../stores/chat'
import { useAuthStore } from '../stores/auth'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'
import MemoryPanel from '../components/chat/MemoryPanel.vue'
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
  error,
} = storeToRefs(store)

const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const showMemoryPanel = ref(false)

onMounted(async () => {
  try {
    await store.loadSessions()
  } catch {
    /* guest mode */
  }
})

watch(
  () => authStore.isAuthenticated,
  async () => {
    store.deleteAllSessions()
    try {
      await store.loadSessions()
    } catch {
      /* guest mode */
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

const showSettings = ref(false)

function toggleContext() {
  keepContext.value = !keepContext.value
}

function toggleSettings() {
  showSettings.value = !showSettings.value
  if (showSettings.value) showMemoryPanel.value = false
}

function toggleMemory() {
  showMemoryPanel.value = !showMemoryPanel.value
  if (showMemoryPanel.value) showSettings.value = false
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
        <div class="header-left">
          <span class="session-title">{{
            currentSessionId
              ? sessions.find((s) => s.id === currentSessionId)?.title || '新对话'
              : 'AI 图书馆助手'
          }}</span>
        </div>
        <div ref="settingsRef" class="header-actions">
          <button class="btn-icon" title="设置" :class="{ active: showSettings }" @click="toggleSettings">
            <AppIcon name="sliders" :size="16" />
          </button>
          <button
            v-if="authStore.isAuthenticated"
            class="btn-icon"
            title="长期记忆"
            :class="{ active: showMemoryPanel }"
            @click="toggleMemory"
          >
            <AppIcon name="user" :size="16" />
          </button>
          <button
            v-if="currentSessionId"
            class="btn-icon"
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
          <button class="btn btn-primary" @click="newChat">
            <AppIcon name="plus" :size="14" />
            <span>新对话</span>
          </button>
        </div>
      </div>

      <MessageList
        :messages="currentMessages"
        :is-streaming="isStreaming && streamingSessionId === currentSessionId"
        :stream-text="streamBuffer"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :current-step="currentStep"
        @send="handleSend"
      />

      <div v-if="error" class="error-banner">
        <span>{{ error }}</span>
        <button class="btn btn-ghost" @click="clearError">
          <AppIcon name="x" :size="14" />
        </button>
      </div>

      <ChatInput :disabled="isStreaming" @send="handleSend" />
    </div>

    <!-- Sidebar -->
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
          <AppIcon name="message-circle" :size="14" class="session-item-icon" />
          <span class="session-item-title">{{ s.title || '新对话' }}</span>
          <button class="btn-delete" title="删除" @click.stop="confirmDelete(s)">
            <AppIcon name="x" :size="12" />
          </button>
        </div>
        <div v-if="sessions.length === 0" class="empty-sessions">
          <div class="empty-icon-wrap">
            <AppIcon name="message-circle" :size="28" />
          </div>
          <p>暂无会话</p>
        </div>
      </div>
      <div v-if="sessions.length > 0" class="sidebar-footer">
        <button class="btn btn-ghost btn-clear" @click="handleClearAll">
          <AppIcon name="trash2" :size="12" />
          清空全部
        </button>
      </div>
    </div>

    <!-- Memory modal -->
    <Transition name="modal">
      <div v-if="showMemoryPanel" class="memory-modal-overlay" @click.self="showMemoryPanel = false">
        <div class="memory-modal-panel">
          <MemoryPanel @close="showMemoryPanel = false" />
        </div>
      </div>
    </Transition>

    <!-- Settings modal -->
    <Transition name="modal">
      <div v-if="showSettings" class="memory-modal-overlay" @click.self="showSettings = false">
        <div class="memory-modal-panel settings-modal-panel">
          <div class="settings-modal-header">
            <h3>设置</h3>
            <button class="btn-close" @click="showSettings = false">
              <AppIcon name="x" :size="14" />
            </button>
          </div>
          <div class="settings-modal-content">
            <div class="settings-item">
              <label class="settings-toggle" title="保留跨轮对话上下文">
                <span class="settings-label">保留上下文</span>
                <span class="toggle-wrap">
                  <input type="checkbox" :checked="keepContext" @change="toggleContext" />
                  <span class="toggle-slider"></span>
                </span>
              </label>
            </div>
          </div>
        </div>
      </div>
    </Transition>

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

/* ---- Main chat area ---- */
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

.header-left {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  flex: 1;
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
  gap: 6px;
  flex-shrink: 0;
}

.btn-icon {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}

.btn-icon:hover {
  background: var(--color-surface-hover);
  border-color: var(--color-border);
  color: var(--color-text);
}

.btn-icon.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-color: var(--color-primary);
}

/* Settings toggle (used inside modal) */
.settings-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  cursor: pointer;
  user-select: none;
}

.settings-label {
  font-size: var(--text-sm);
  color: var(--color-text);
  font-weight: 500;
}

.toggle-wrap {
  display: flex;
  align-items: center;
}

.toggle-wrap input {
  display: none;
}

.toggle-slider {
  position: relative;
  width: 28px;
  height: 16px;
  border-radius: 8px;
  background: var(--color-border);
  transition: background var(--transition-fast);
}

.toggle-slider::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 2px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: white;
  transition: transform var(--transition-fast);
}

.toggle-wrap input:checked + .toggle-slider {
  background: var(--color-primary);
}

.toggle-wrap input:checked + .toggle-slider::after {
  transform: translateX(12px);
}

/* ---- Error banner ---- */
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

/* ---- Chat sidebar ---- */
.chat-sidebar {
  width: 260px;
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
  background: var(--color-bg);
  padding: 1px 7px;
  border-radius: 10px;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px;
}

.session-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  font-size: var(--text-sm);
  transition: background var(--transition-fast);
}

.session-item:hover {
  background: var(--color-surface-hover);
}

.session-item.active {
  background: var(--color-primary-light);
}

.session-item-icon {
  color: var(--color-text-muted);
  flex-shrink: 0;
}

.session-item.active .session-item-icon {
  color: var(--color-primary);
}

.session-item-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.btn-delete {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  opacity: 0;
  transition: all 0.15s;
}

.session-item:hover .btn-delete {
  opacity: 1;
}

.btn-delete:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.empty-sessions {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-10) var(--space-4);
  text-align: center;
  color: var(--color-text-muted);
  gap: var(--space-2);
}

.empty-icon-wrap {
  opacity: 0.5;
}

.empty-sessions p {
  font-size: var(--text-sm);
}

.sidebar-footer {
  padding: var(--space-2) var(--space-3);
  border-top: 1px solid var(--color-border);
}

.btn-clear {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  color: var(--color-error);
  font-size: var(--text-sm);
  padding: 6px;
}

/* ---- Memory modal ---- */
.memory-modal-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay-bg);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.memory-modal-panel {
  width: 420px;
  max-width: 90vw;
  max-height: 80vh;
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.15s ease;
}

.modal-enter-active .memory-modal-panel,
.modal-leave-active .memory-modal-panel {
  transition: transform 0.2s ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-from .memory-modal-panel {
  transform: scale(0.95) translateY(8px);
}

.modal-leave-to .memory-modal-panel {
  transform: scale(0.95) translateY(8px);
}

/* Settings modal */
.settings-modal-panel {
  width: 340px;
}

.settings-modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px var(--space-5);
  border-bottom: 1px solid var(--color-border);
}

.settings-modal-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
}

.settings-modal-content {
  padding: var(--space-4) var(--space-5);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.btn-close {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}

.btn-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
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

  .memory-modal-panel,
  .settings-modal-panel {
    width: 100%;
    max-width: 100%;
    max-height: 100vh;
    border-radius: 0;
  }
}
</style>
