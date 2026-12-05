<script setup>
/** 侧栏账户入口：头像点击弹出个人面板，集中放置资料、改密、长期记忆与退出 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import * as authApi from '../../api/auth'
import { extractErrorMessage } from '../../api/client'
import { notify } from '../../composables/useNotice'
import { useAuthStore } from '../../stores/auth'
import AppIcon from '../common/AppIcon.vue'
import ModalShell from '../common/ModalShell.vue'

const emit = defineEmits(['logout', 'password-changed'])

const auth = useAuthStore()
const router = useRouter()

const open = ref(false)
const rootRef = ref(null)
const triggerRef = ref(null)
const menuRef = ref(null)

const displayName = computed(() => auth.displayName || auth.user?.username || '')
const initial = computed(() => {
  const name = String(displayName.value || '').trim()
  return name ? Array.from(name)[0].toUpperCase() : '·'
})
const roleLabel = computed(() => {
  const role = auth.user?.role
  return { student: '学生', teacher: '教师', admin: '管理员' }[role] || role || ''
})

/** 菜单条目信息 */
function menuItems() {
  return menuRef.value ? Array.from(menuRef.value.querySelectorAll('[role="menuitem"]')) : []
}

/** 关闭菜单信息 */
function closeMenu({ restoreFocus = false } = {}) {
  open.value = false
  if (restoreFocus) triggerRef.value?.focus({ preventScroll: true })
}

/** 切换菜单信息 */
function toggleMenu() {
  if (open.value) closeMenu()
  else open.value = true
}

/**
 * 菜单Keydown信息
 *
 * @param event 参数值
 */
function onMenuKeydown(event) {
  const items = menuItems()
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
  } else if (event.key === 'Tab') {
    closeMenu()
  }
}

/** DocumentKeydown信息 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  closeMenu({ restoreFocus: true })
}

/** DocumentPointerdown信息 */
function onDocumentPointerdown(event) {
  if (rootRef.value && !rootRef.value.contains(event.target)) closeMenu()
}

watch(open, (value) => {
  if (value) {
    document.addEventListener('keydown', onDocumentKeydown)
    document.addEventListener('pointerdown', onDocumentPointerdown)
  } else {
    document.removeEventListener('keydown', onDocumentKeydown)
    document.removeEventListener('pointerdown', onDocumentPointerdown)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onDocumentKeydown)
  document.removeEventListener('pointerdown', onDocumentPointerdown)
})

// 个人资料
const profileOpen = ref(false)
const profileSaving = ref(false)
const profileError = ref('')
const profileForm = ref({ full_name: '', department: '', major: '', grade: '' })

/**
 * 打开Profile信息
 */
function openProfile() {
  closeMenu()
  const user = auth.user || {}
  profileForm.value = {
    full_name: user.full_name || '',
    department: user.department || '',
    major: user.major || '',
    grade: user.grade || '',
  }
  profileError.value = ''
  profileOpen.value = true
}

/**
 * 保存Profile信息
 */
async function saveProfile() {
  if (profileSaving.value) return
  profileSaving.value = true
  profileError.value = ''
  try {
    const data = await authApi.updateMe({
      full_name: profileForm.value.full_name,
      department: profileForm.value.department,
      major: profileForm.value.major,
      grade: profileForm.value.grade,
    })
    auth.updateUser(data)
    profileOpen.value = false
    notify('个人资料已更新')
  } catch (e) {
    profileError.value = extractErrorMessage(e, '保存个人资料失败')
  } finally {
    profileSaving.value = false
  }
}

// 修改密码
const passwordOpen = ref(false)
const pwdSaving = ref(false)
const pwdError = ref('')
const pwdForm = ref({ old: '', next: '', confirm: '' })
const canSubmitPwd = computed(
  () =>
    pwdForm.value.old.length > 0 &&
    pwdForm.value.next.length >= 6 &&
    pwdForm.value.next === pwdForm.value.confirm,
)
const pwdMismatch = computed(
  () => pwdForm.value.confirm.length > 0 && pwdForm.value.next !== pwdForm.value.confirm,
)

/** 打开Password信息 */
function openPassword() {
  closeMenu()
  pwdForm.value = { old: '', next: '', confirm: '' }
  pwdError.value = ''
  passwordOpen.value = true
}

/** 关闭Password信息 */
function closePassword() {
  if (pwdSaving.value) return
  passwordOpen.value = false
  pwdError.value = ''
}

/**
 * 提交Password信息
 */
async function submitPassword() {
  if (!canSubmitPwd.value || pwdSaving.value) return
  pwdSaving.value = true
  pwdError.value = ''
  try {
    await authApi.changePassword(pwdForm.value.old, pwdForm.value.next)
    passwordOpen.value = false
    notify('密码已修改，请重新登录')
    emit('password-changed')
  } catch (e) {
    pwdError.value = extractErrorMessage(e, '修改密码失败')
  } finally {
    pwdSaving.value = false
  }
}

/** go记忆信息 */
function goMemory() {
  closeMenu()
  router.push('/memory')
}

/** logout信息 */
function logout() {
  closeMenu()
  emit('logout')
}

// 菜单打开后把焦点交给第一项，键盘用户可以立刻继续操作
watch(open, (value) => {
  if (!value) return
  nextTick(() => menuItems()[0]?.focus())
})
</script>

<template>
  <div ref="rootRef" class="account-panel">
    <button
      ref="triggerRef"
      class="account-trigger"
      type="button"
      aria-haspopup="menu"
      :aria-expanded="open"
      @click="toggleMenu"
    >
      <span class="account-avatar" aria-hidden="true">{{ initial }}</span>
      <span class="account-copy">
        <strong class="account-name" :title="displayName">{{ displayName }}</strong>
        <small class="account-role">{{ roleLabel }}</small>
      </span>
      <AppIcon name="chevron-up" :size="14" class="account-caret" :class="{ open }" />
    </button>

    <Transition name="account-pop">
      <div
        v-if="open"
        ref="menuRef"
        class="account-menu"
        role="menu"
        aria-label="账户"
        @keydown="onMenuKeydown"
      >
        <header class="account-menu-head">
          <span class="account-avatar large" aria-hidden="true">{{ initial }}</span>
          <span class="account-menu-copy">
            <strong>{{ displayName }}</strong>
            <span>@{{ auth.user?.username }}</span>
            <small>{{ roleLabel }}</small>
          </span>
        </header>
        <button class="account-menu-item" type="button" role="menuitem" @click="openProfile">
          <AppIcon name="user" :size="16" />
          个人资料
        </button>
        <button class="account-menu-item" type="button" role="menuitem" @click="openPassword">
          <AppIcon name="pencil" :size="16" />
          修改密码
        </button>
        <button class="account-menu-item" type="button" role="menuitem" @click="goMemory">
          <AppIcon name="book-open" :size="16" />
          长期记忆
        </button>
        <button class="account-menu-item danger" type="button" role="menuitem" @click="logout">
          <AppIcon name="log-out" :size="16" />
          退出登录
        </button>
      </div>
    </Transition>

    <ModalShell
      v-if="profileOpen"
      :show="true"
      title="个人资料"
      max-width="480px"
      @close="profileOpen = false"
    >
      <form id="profile-form" @submit.prevent="saveProfile">
        <div class="profile-identity">
          <span class="account-avatar large" aria-hidden="true">{{ initial }}</span>
          <div>
            <strong>{{ displayName }}</strong>
            <p class="muted small">@{{ auth.user?.username }} · {{ roleLabel }}</p>
          </div>
        </div>
        <div class="form-group">
          <label for="profile-full-name">显示名</label>
          <input id="profile-full-name" v-model="profileForm.full_name" class="form-input" maxlength="100" />
        </div>
        <div class="form-group">
          <label for="profile-department">院系</label>
          <input
            id="profile-department"
            v-model="profileForm.department"
            class="form-input"
            maxlength="100"
          />
        </div>
        <div class="form-group">
          <label for="profile-major">专业</label>
          <input id="profile-major" v-model="profileForm.major" class="form-input" maxlength="100" />
        </div>
        <div class="form-group">
          <label for="profile-grade">年级</label>
          <input id="profile-grade" v-model="profileForm.grade" class="form-input" maxlength="20" />
        </div>
        <p v-if="profileError" class="notice-banner error" role="alert">
          <span class="banner-text">
            <AppIcon name="info" :size="15" />
            <span>{{ profileError }}</span>
          </span>
        </p>
      </form>
      <template #footer>
        <button class="btn btn-secondary" :disabled="profileSaving" @click="profileOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="profile-form" :disabled="profileSaving">
          {{ profileSaving ? '保存中…' : '保存' }}
        </button>
      </template>
    </ModalShell>

    <ModalShell v-if="passwordOpen" :show="true" title="修改密码" max-width="440px" @close="closePassword">
      <form id="password-form" @submit.prevent="submitPassword">
        <div class="form-group">
          <label for="pwd-old">当前密码</label>
          <input
            id="pwd-old"
            v-model="pwdForm.old"
            type="password"
            autocomplete="current-password"
            class="form-input"
          />
        </div>
        <div class="form-group">
          <label for="pwd-new">新密码</label>
          <input
            id="pwd-new"
            v-model="pwdForm.next"
            type="password"
            autocomplete="new-password"
            class="form-input"
          />
          <p class="pwd-hint">至少 6 位</p>
        </div>
        <div class="form-group">
          <label for="pwd-confirm">确认新密码</label>
          <input
            id="pwd-confirm"
            v-model="pwdForm.confirm"
            type="password"
            autocomplete="new-password"
            class="form-input"
          />
          <p v-if="pwdMismatch" class="pwd-error" role="alert">两次输入的新密码不一致</p>
        </div>
        <p v-if="pwdError" class="notice-banner error" role="alert">
          <span class="banner-text">
            <AppIcon name="info" :size="15" />
            <span>{{ pwdError }}</span>
          </span>
        </p>
      </form>
      <template #footer>
        <button class="btn btn-secondary" :disabled="pwdSaving" @click="closePassword">取消</button>
        <button
          class="btn btn-primary"
          type="submit"
          form="password-form"
          :disabled="!canSubmitPwd || pwdSaving"
        >
          {{ pwdSaving ? '提交中…' : '确认修改' }}
        </button>
      </template>
    </ModalShell>
  </div>
</template>

<style scoped>
.account-panel {
  position: relative;
  flex: 1;
  min-width: 0;
}

.account-trigger {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  min-width: 0;
  padding: var(--space-1) var(--space-2);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
  transition: background var(--transition-fast);
}

.account-trigger:hover,
.account-trigger[aria-expanded='true'] {
  background: var(--color-bg-subtle);
}

.account-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
}

.account-avatar.large {
  width: 40px;
  height: 40px;
  font-size: var(--text-base);
}

.account-copy {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  line-height: 1.3;
}

.account-name {
  overflow: hidden;
  color: var(--color-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-role {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.account-caret {
  flex-shrink: 0;
  color: var(--color-text-muted);
  transition: transform var(--transition-fast);
}

.account-caret.open {
  transform: rotate(180deg);
}

.account-menu {
  position: absolute;
  /** 左侧与账户行对齐，右侧越过账号列到主题按钮前沿；抬高 14px， */
  left: 0;
  right: calc(-1 * var(--space-2));
  bottom: calc(100% + 14px);
  z-index: var(--z-menu);
  padding: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
}

.account-menu-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--color-border);
  margin-bottom: var(--space-1);
}

.account-menu-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  line-height: 1.35;
}

.account-menu-copy strong {
  overflow: hidden;
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-menu-copy span,
.account-menu-copy small {
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-menu-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
}

.account-menu-item:hover,
.account-menu-item:focus-visible {
  background: var(--color-bg-subtle);
}

.account-menu-item.danger {
  color: var(--color-error-text);
}

.profile-identity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.profile-identity p {
  margin: var(--space-1) 0 0;
}

.pwd-hint {
  margin: var(--space-1) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.pwd-error {
  margin: var(--space-1) 0 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

.account-pop-enter-active,
.account-pop-leave-active {
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.account-pop-enter-from,
.account-pop-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

@media (prefers-reduced-motion: reduce) {
  .account-pop-enter-active,
  .account-pop-leave-active {
    transition: none;
  }
}
</style>
