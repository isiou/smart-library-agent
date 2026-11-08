<script setup>
/**
 * 侧栏里的会话历史面板。
 *
 * 会话列表从对话页搬进左侧栏：对话页只保留单栏对话区，切换会话、新建与清空
 * 都在侧栏完成。选择会话走 `/chat/:sessionId` 路由，不在组件内另改一份当前会话。分组、删除确认与加载状态沿用原对话页的行为，避免两处各写一套。
 */
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '../../api/client'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import { beijingDateKey } from '../../utils/format'
import AppIcon from '../common/AppIcon.vue'
import ConfirmDialog from '../common/ConfirmDialog.vue'

const emit = defineEmits(['selected', 'new-chat'])

const store = useChatStore()
const authStore = useAuthStore()
const route = useRoute()
const router = useRouter()
const { sessions, sessionsLoading, sessionsError, currentSessionId, streamingSessionId } = storeToRefs(store)

const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const showClearAllConfirm = ref(false)
const confirmBusy = ref(false)
const confirmError = ref('')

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

onMounted(() => {
  store.loadSessions().catch(() => {
    // 失败状态由 sessionsError 呈现；这里只防未处理的 rejection。
  })
})

async function selectSession(id) {
  const sameSession = route.name === 'chat' && String(route.params.sessionId || '') === String(id)
  if (sameSession) {
    // 同一地址再点一次表示重试；路由不会变化，直接重新加载历史。
    await store.loadHistory(id).catch(() => {})
  } else {
    // 会话详情走路由：刷新、分享与浏览器前进后退都回到同一条会话。
    router.push({ name: 'chat', params: { sessionId: id } })
  }
  emit('selected')
}

/** 开一个新对话。不预创建服务端会话，真正的会话在首次发送时创建。 */
function newChat() {
  emit('new-chat')
  // /chat 由 ChatView 的路由监听负责清空当前会话；这里只负责把地址切回默认入口。
  if (route.params.sessionId) router.push('/chat')
  else store.startNewChat()
}

function confirmDelete(session) {
  deletingSessionId.value = session.id
  deletingSessionTitle.value = session.title || '新对话'
  confirmError.value = ''
  showDeleteConfirm.value = true
}

async function handleDeleteConfirm() {
  if (!deletingSessionId.value || confirmBusy.value) return
  confirmBusy.value = true
  confirmError.value = ''
  try {
    await store.deleteSession(deletingSessionId.value)
    showDeleteConfirm.value = false
    deletingSessionId.value = null
  } catch (e) {
    confirmError.value = extractErrorMessage(e, '删除会话失败，请稍后重试')
  } finally {
    confirmBusy.value = false
  }
}

function handleClearAll() {
  confirmError.value = ''
  showClearAllConfirm.value = true
}

async function handleClearAllConfirm() {
  if (confirmBusy.value) return
  confirmBusy.value = true
  confirmError.value = ''
  try {
    await store.deleteAllSessions()
    showClearAllConfirm.value = false
  } catch (e) {
    confirmError.value = extractErrorMessage(e, '清空会话失败，请稍后重试')
  } finally {
    confirmBusy.value = false
  }
}
</script>

<template>
  <div class="session-panel" role="region" aria-label="会话">
    <button class="session-new" type="button" @click="newChat">
      <AppIcon name="plus" :size="15" />
      开启新对话
    </button>

    <nav class="session-list" aria-label="会话列表">
      <div v-if="sessionsLoading" class="session-status" role="status">
        <AppIcon name="loader" :size="14" />
        正在载入会话…
      </div>
      <div v-else-if="sessionsError" class="session-status error" role="alert">
        <span>{{ sessionsError }}</span>
        <button class="session-retry" type="button" @click="store.loadSessions()">重试</button>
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

      <div v-if="!sessions.length && !sessionsLoading && !sessionsError" class="session-empty">
        <span class="session-empty-icon" aria-hidden="true">
          <AppIcon name="message-circle" :size="18" />
        </span>
        <p class="session-empty-title">
          {{ authStore.isAuthenticated ? '暂无会话' : '登录后可保存历史会话' }}
        </p>
        <p class="session-empty-hint">
          {{ authStore.isAuthenticated ? '从一次提问开始' : '游客对话不会保留' }}
        </p>
      </div>
    </nav>

    <div v-if="sessions.length" class="session-foot">
      <button class="session-clear" type="button" @click="handleClearAll">
        <AppIcon name="trash2" :size="14" />
        清空全部会话
      </button>
    </div>

    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除会话"
      :message="`确定要删除「${deletingSessionTitle}」吗？`"
      :busy="confirmBusy"
      :error="confirmError"
      confirm-label="删除"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />
    <ConfirmDialog
      :show="showClearAllConfirm"
      title="清空全部会话"
      message="确定要删除所有会话记录吗？此操作不可撤销"
      :busy="confirmBusy"
      :error="confirmError"
      confirm-label="清空"
      @confirm="handleClearAllConfirm"
      @cancel="showClearAllConfirm = false"
    />
  </div>
</template>

<style scoped>
.session-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.session-new {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex-shrink: 0;
  height: 36px;
  margin: 0 var(--space-3) var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast),
    border-color var(--transition-fast);
}

.session-new:hover {
  border-color: transparent;
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.session-list {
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

.group-label:first-child {
  margin-top: var(--space-1);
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
  background: var(--color-bg-subtle);
}

/* 选中态与导航共用浅蓝药丸；亮蓝留给主行动点。 */
.session-row.active {
  background: var(--color-nav-active);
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

.session-status {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.session-status.error {
  flex-wrap: wrap;
  color: var(--color-error-text);
}

.session-retry {
  border: none;
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
  text-decoration: underline;
}

.session-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 0 var(--space-3) var(--space-6);
  text-align: center;
}

.session-empty-icon {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  margin-bottom: 2px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
}

.session-empty-title {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.session-empty-hint {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.session-foot {
  flex-shrink: 0;
  padding: 4px var(--space-2) var(--space-2);
  border-top: 1px solid var(--color-sidebar-border);
}

.session-clear {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 7px var(--space-2);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.session-clear:hover {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}
</style>
