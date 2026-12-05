<script setup>
/** 侧栏里的会话历史面板 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '../../api/client'
import { notify } from '../../composables/useNotice'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import { groupSessions } from '../../utils/sessionGroups'
import AppIcon from '../common/AppIcon.vue'
import ConfirmDialog from '../common/ConfirmDialog.vue'
import SessionPickerDialog from './SessionPickerDialog.vue'

const emit = defineEmits(['selected', 'new-chat'])

const store = useChatStore()
const authStore = useAuthStore()
const route = useRoute()
const router = useRouter()
const { sessions, sessionsLoading, sessionsError, currentSessionId, streamingSessionId } = storeToRefs(store)

const showDeleteConfirm = ref(false)
const deletingSessionId = ref(null)
const deletingSessionTitle = ref('')
const confirmBusy = ref(false)
const confirmError = ref('')
const rowMenuId = ref('')
const rowMenuUp = ref(false)
let rowMenuEl = null
let rowMenuTrigger = null
const renamingFocusId = ref('')
const renamingId = ref('')
const renameDraft = ref('')
const renameBusy = ref(false)
const pickerOpen = ref(false)
const panelRef = ref(null)

const groupedSessions = computed(() => groupSessions(sessions.value))

onMounted(() => {
  store.loadSessions()
  document.addEventListener('pointerdown', onDocumentPointerdown)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointerdown)
})

/** DocumentPointerdown信息 */
function onDocumentPointerdown(event) {
  if (event.target instanceof Element && event.target.closest('.row-menu')) return
  rowMenuId.value = ''
}

/**
 * 切换Row菜单信息
 *
 * @param sessionId 参数值
 * @param event 参数值
 */
function toggleRowMenu(sessionId, event) {
  if (rowMenuId.value === sessionId) {
    rowMenuId.value = ''
    return
  }
  const button = event?.currentTarget
  const list = button?.closest('.session-list')
  if (button && list) {
    const buttonRect = button.getBoundingClientRect()
    const listRect = list.getBoundingClientRect()
    // 底部展开必须向上，否则会被滚动容器裁掉
    rowMenuUp.value = buttonRect.bottom + 150 > listRect.bottom
  }
  rowMenuTrigger = button || null
  rowMenuId.value = sessionId
  nextTick(() => rowMenuItems()[0]?.focus())
}

/** 设置Row菜单El信息 */
function setRowMenuEl(el) {
  rowMenuEl = el
}

/** row菜单条目信息 */
function rowMenuItems() {
  return rowMenuEl ? Array.from(rowMenuEl.querySelectorAll('[role="menuitem"]')) : []
}

/** 聚焦Row信息 */
function focusRow(sessionId) {
  nextTick(() => {
    document.querySelector(`[data-session-id="${sessionId}"] .row-main`)?.focus()
  })
}

/** 关闭Row菜单信息 */
function closeRowMenu({ restoreFocus = false } = {}) {
  rowMenuId.value = ''
  if (restoreFocus) nextTick(() => rowMenuTrigger?.focus())
}

/**
 * Row菜单Keydown信息
 *
 * @param event 参数值
 */
function onRowMenuKeydown(event) {
  const items = rowMenuItems()
  if (!items.length) return
  const currentIndex = items.indexOf(document.activeElement)
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    const delta = event.key === 'ArrowDown' ? 1 : -1
    const next = currentIndex < 0 ? 0 : (currentIndex + delta + items.length) % items.length
    items[next].focus()
  } else if (event.key === 'Home') {
    event.preventDefault()
    items[0].focus()
  } else if (event.key === 'End') {
    event.preventDefault()
    items[items.length - 1].focus()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    closeRowMenu({ restoreFocus: true })
  } else if (event.key === 'Tab') {
    closeRowMenu()
  }
}

/** 启动Rename信息 */
function startRename(session) {
  rowMenuId.value = ''
  renamingId.value = session.id
  renamingFocusId.value = session.id
  renameDraft.value = session.title || ''
  nextTick(() => {
    document.getElementById(`session-rename-${session.id}`)?.focus()
  })
}

/** 取消Rename信息 */
function cancelRename(sessionId = renamingFocusId.value) {
  renamingId.value = ''
  renameDraft.value = ''
  renamingFocusId.value = ''
  if (sessionId) focusRow(sessionId)
}

/**
 * commitRename信息
 *
 * @param session 参数值
 */
async function commitRename(session) {
  if (renameBusy.value) return
  const title = renameDraft.value.trim()
  if (!title) {
    notify('会话名称不能为空', 'error')
    return
  }
  if (title === (session.title || '')) {
    cancelRename(session.id)
    return
  }
  renameBusy.value = true
  try {
    await store.renameSession(session.id, title)
    renamingId.value = ''
    renameDraft.value = ''
    renamingFocusId.value = ''
    notify('会话已重命名')
    focusRow(session.id)
  } catch (e) {
    notify(extractErrorMessage(e, '重命名失败'), 'error')
  } finally {
    renameBusy.value = false
  }
}

/** 切换Pin信息 */
async function togglePin(session) {
  rowMenuId.value = ''
  try {
    await store.pinSessions([session.id], !session.pinned)
    notify(session.pinned ? '已取消置顶' : '会话已置顶')
  } catch (e) {
    notify(extractErrorMessage(e, '置顶失败'), 'error')
  } finally {
    focusRow(session.id)
  }
}

/** 打开Picker信息 */
function openPicker() {
  rowMenuId.value = ''
  pickerOpen.value = true
}

/** 关闭Picker信息 */
function closePicker() {
  pickerOpen.value = false
}

/** 选择会话信息 */
async function selectSession(id) {
  const sameSession = route.name === 'chat' && String(route.params.sessionId || '') === String(id)
  if (sameSession) {
    // 同一地址再点一次表示重试；路由不会变化，直接重新加载历史
    await store.loadHistory(id)
  } else {
    // 会话详情走路由：刷新、分享与浏览器前进后退都回到同一条会话
    router.push({ name: 'chat', params: { sessionId: id } })
  }
  emit('selected')
}

/** 开一个新对话 */
function newChat() {
  emit('new-chat')
  // /chat 由 ChatView 的路由监听负责清空当前会话；这里只负责把地址切回默认入口
  if (route.params.sessionId) router.push('/chat')
  else store.startNewChat()
}

/** 确认删除信息 */
function confirmDelete(session) {
  rowMenuId.value = ''
  deletingSessionId.value = session.id
  deletingSessionTitle.value = session.title || '新对话'
  confirmError.value = ''
  showDeleteConfirm.value = true
}

/**
 * 处理删除确认信息
 */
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
</script>

<template>
  <div ref="panelRef" class="session-panel" role="region" aria-label="会话">
    <div class="session-head">
      <button class="session-new" type="button" @click="newChat">
        <AppIcon name="plus" :size="15" />
        开启新对话
      </button>
      <button
        v-if="sessions.length"
        class="session-select"
        type="button"
        title="选择对话"
        aria-label="选择对话"
        @click="openPicker"
      >
        <AppIcon name="clipboard-list" :size="15" />
      </button>
    </div>

    <nav class="session-list" aria-label="会话列表">
      <div v-if="sessionsLoading" class="session-status" role="status">
        <AppIcon name="loader" :size="14" />
        正在载入会话…
      </div>
      <div v-else-if="sessionsError" class="session-status error" role="alert">
        <span>{{ sessionsError }}</span>
        <button class="session-retry" type="button" @click="store.loadSessions()">重试</button>
      </div>
      <template v-for="group in groupedSessions" :key="group.key">
        <p class="group-label">{{ group.label }}</p>
        <div
          v-for="s in group.items"
          :key="s.id"
          class="session-row"
          :data-session-id="s.id"
          :class="{ active: s.id === currentSessionId, streaming: s.id === streamingSessionId }"
        >
          <div v-if="renamingId === s.id" class="row-rename">
            <input
              :id="`session-rename-${s.id}`"
              v-model="renameDraft"
              class="form-input row-rename-input"
              maxlength="200"
              aria-label="会话名称"
              @keydown.enter.prevent="commitRename(s)"
              @keydown.esc="cancelRename(s.id)"
            />
            <button
              class="row-rename-btn"
              type="button"
              title="保存名称"
              aria-label="保存名称"
              :disabled="renameBusy"
              @click="commitRename(s)"
            >
              <AppIcon name="check" :size="14" />
            </button>
            <button
              class="row-rename-btn"
              type="button"
              title="取消重命名"
              aria-label="取消重命名"
              :disabled="renameBusy"
              @click="cancelRename(s.id)"
            >
              <AppIcon name="x" :size="14" />
            </button>
          </div>
          <template v-else>
            <button
              type="button"
              class="row-main"
              :title="s.title || '新对话'"
              :aria-current="s.id === currentSessionId ? 'page' : undefined"
              @click="selectSession(s.id)"
            >
              <AppIcon v-if="s.pinned" name="pin" :size="11" class="row-pin" />
              <span class="row-text">{{ s.title || '新对话' }}</span>
            </button>
            <span v-if="s.id === streamingSessionId" class="row-stream" role="status" aria-label="正在生成">
              <AppIcon name="loader" :size="12" />
            </span>
            <button
              type="button"
              class="row-more"
              title="会话操作"
              aria-label="会话操作"
              aria-haspopup="menu"
              :aria-controls="`session-row-menu-${s.id}`"
              :aria-expanded="rowMenuId === s.id"
              @click.stop="toggleRowMenu(s.id, $event)"
            >
              <AppIcon name="more-horizontal" :size="14" />
            </button>
            <div
              v-if="rowMenuId === s.id"
              :id="`session-row-menu-${s.id}`"
              :ref="setRowMenuEl"
              class="row-menu"
              :class="{ 'row-menu--up': rowMenuUp }"
              role="menu"
              @keydown="onRowMenuKeydown"
            >
              <button type="button" role="menuitem" @click.stop="startRename(s)">
                <AppIcon name="pencil" :size="13" />
                重命名
              </button>
              <button type="button" role="menuitem" @click.stop="togglePin(s)">
                <AppIcon name="pin" :size="13" />
                {{ s.pinned ? '取消置顶' : '置顶' }}
              </button>
              <button type="button" role="menuitem" class="danger" @click.stop="confirmDelete(s)">
                <AppIcon name="trash2" :size="13" />
                删除
              </button>
            </div>
          </template>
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

    <ConfirmDialog
      :show="showDeleteConfirm"
      title="删除会话"
      :message="`确定要删除「${deletingSessionTitle}」吗？`"
      :busy="confirmBusy"
      :error="confirmError"
      confirm-label="删除"
      tone="danger"
      @confirm="handleDeleteConfirm"
      @cancel="showDeleteConfirm = false"
    />

    <SessionPickerDialog :show="pickerOpen" :sessions="sessions" @close="closePicker" @done="closePicker" />
  </div>
</template>

<style scoped>
.session-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.session-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 var(--space-3) var(--space-2);
  flex-shrink: 0;
}

.session-new {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex: 1;
  height: 36px;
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

.session-select {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast),
    border-color var(--transition-fast);
}

.session-select:hover {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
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
  position: relative;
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

/** 选中态与导航共用浅蓝药丸；亮蓝留给主行动点 */
.session-row.active {
  background: var(--color-nav-active);
}

.row-pin {
  flex-shrink: 0;
  margin-right: var(--space-1);
  color: var(--color-primary-text);
}

.row-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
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

/** 更多操作悬停或键盘聚焦才出现 —— 常驻一排按钮是纯噪音 */
.row-more {
  position: relative;
  display: none;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  flex-shrink: 0;
  cursor: pointer;
}

/** 视觉 24px，实际命中区扩到 32px，触屏不容易误触相邻会话 */
.row-more::before {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: var(--radius-sm);
}

.session-row:hover .row-more,
.session-row:focus-within .row-more,
.row-more[aria-expanded='true'] {
  display: inline-flex;
}

.row-more:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.row-menu {
  position: absolute;
  right: var(--space-1);
  top: calc(100% - 2px);
  z-index: var(--z-menu);
  min-width: 132px;
  padding: var(--space-1);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
}

.row-menu--up {
  top: auto;
  bottom: calc(100% - 2px);
}

.row-menu button {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 6px var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
}

.row-menu button:hover {
  background: var(--color-bg-subtle);
}

.row-menu button.danger {
  color: var(--color-error-text);
}

.row-rename {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  width: 100%;
  padding: var(--space-1) 0;
}

.row-rename-input {
  flex: 1;
  min-width: 0;
  height: 30px;
  padding: 0 var(--space-2);
  font-size: var(--text-sm);
}

.row-rename-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
}

.row-rename-btn:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

/** 触屏没有 hover，操作入口必须常显 */
@media (hover: none) {
  .session-row .row-more {
    display: inline-flex;
  }
}

.session-status {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: var(--space-2) var(--space-2);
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
</style>
