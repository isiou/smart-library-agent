<script setup>
import { onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '../stores/chat'
import MessageList from '../components/chat/MessageList.vue'
import ChatInput from '../components/chat/ChatInput.vue'

const store = useChatStore()
const { currentSessionId, currentMessages, isStreaming, streamBuffer, toolCalls, sessions, error } =
  storeToRefs(store)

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
</script>

<template>
  <div class="chat-container">
    <div class="chat-main">
      <div class="chat-header">
        <span class="session-title">
          {{
            currentSessionId ? sessions.find((s) => s.id === currentSessionId)?.title || '新对话' : '新对话'
          }}
        </span>
        <button class="new-chat-btn" @click="newChat">+ 新对话</button>
      </div>
      <MessageList
        :messages="currentMessages"
        :is-streaming="isStreaming"
        :stream-text="streamBuffer"
        :tool-calls="toolCalls"
      />
      <div v-if="error" class="chat-error">{{ error }}</div>
      <ChatInput :disabled="isStreaming" @send="handleSend" />
    </div>

    <div class="chat-sidebar">
      <div class="sidebar-header">会话列表</div>
      <div class="session-list">
        <div
          v-for="s in sessions"
          :key="s.id"
          class="session-item"
          :class="{ active: s.id === currentSessionId }"
          @click="selectSession(s.id)"
        >
          <span class="session-item-title">{{ s.title || '新对话' }}</span>
        </div>
        <div v-if="sessions.length === 0" class="no-sessions">暂无会话，开始新对话吧</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat-container {
  display: flex;
  gap: 16px;
  height: calc(100vh - 80px);
}
.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--bg-card);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  overflow: hidden;
}
.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  border-bottom: 1px solid var(--border);
}
.session-title {
  font-weight: 600;
  font-size: 15px;
}
.new-chat-btn {
  padding: 6px 14px;
  background: var(--primary);
  color: #fff;
  border: none;
  border-radius: var(--radius);
  font-size: 13px;
}
.new-chat-btn:hover {
  background: var(--primary-dark);
}
.chat-error {
  padding: 8px 16px;
  background: #fef2f2;
  color: var(--error);
  font-size: 13px;
  text-align: center;
}
.chat-sidebar {
  width: 240px;
  background: var(--bg-card);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.sidebar-header {
  padding: 12px 16px;
  font-weight: 600;
  font-size: 14px;
  border-bottom: 1px solid var(--border);
}
.session-list {
  flex: 1;
  overflow-y: auto;
}
.session-item {
  padding: 10px 16px;
  cursor: pointer;
  font-size: 14px;
  border-bottom: 1px solid var(--border);
  transition: background 0.1s;
}
.session-item:hover {
  background: var(--bg);
}
.session-item.active {
  background: #eff6ff;
  border-left: 3px solid var(--primary);
}
.session-item-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
}
.no-sessions {
  padding: 20px 16px;
  color: var(--text-light);
  font-size: 13px;
  text-align: center;
}
</style>
