<script setup>
import { onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '../stores/chat'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'

const store = useChatStore()
const {
  currentSessionId,
  currentMessages,
  isStreaming,
  streamBuffer,
  toolCalls,
  ragSources,
  currentStep,
  sessions,
  error,
} = storeToRefs(store)

const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')

onMounted(async () => {
  try {
    await store.loadSessions()
  } catch {
    // will create on first message
  }
})

async function handleSend(content) {
  await store.sendMessage(content)
}

function selectSession(id) {
  store.loadHistory(id)
}

async function newChat() {
  await store.createSession()
}

function confirmDelete(session) {
  deletingSessionId.value = session.id
  deletingSessionTitle.value = session.title || '新对话'
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (deletingSessionId.value) {
    await store.deleteSession(deletingSessionId.value)
  }
  showDeleteConfirm.value = false
  deletingSessionId.value = null
}

async function handleClearAll() {
  await store.deleteAllSessions()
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
        :is-streaming="isStreaming"
        :stream-text="streamBuffer"
        :tool-calls="toolCalls"
        :rag-sources="ragSources"
        :current-step="currentStep"
        @send="handleSend"
      />

      <div v-if="error" class="error-banner">
        <span>{{ error }}</span>
        <button class="btn btn-ghost" @click="error = null"><AppIcon name="x" :size="14" /></button>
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

    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除会话"
      :message="`确定要删除「${deletingSessionTitle}」吗？`"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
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
