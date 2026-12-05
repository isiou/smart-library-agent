<script setup>
/** 主题切换：跟随系统 / 浅色 / 深色 */
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { useThemeMode } from '../../composables/useThemeMode'

const { mode, resolved, options, setMode } = useThemeMode()

const open = ref(false)
const rootRef = ref(null)
const triggerRef = ref(null)
const menuRef = ref(null)
// 触发器与菜单的 id 同源生成，供 aria-controls 关联（同 PersonaLifecycleBar 的做法）
const triggerId = useId()
const menuId = useId()

const current = computed(() => options.find((item) => item.value === mode.value) || options[0])

/** 菜单里的三档选项（真实按钮，读屏按 menuitemradio 播报选中态） */
function menuItems() {
  return menuRef.value ? Array.from(menuRef.value.querySelectorAll('[role="menuitemradio"]')) : []
}

/** 聚焦菜单条目信息 */
function focusMenuItem(items, index) {
  const target = items[index]
  if (target) target.focus()
}

/** 聚焦Trigger信息 */
function focusTrigger() {
  triggerRef.value?.focus({ preventScroll: true })
}

/** 打开菜单并把焦点移入当前（或第一个）档位 */
function openMenu() {
  open.value = true
  nextTick(() => {
    const items = menuItems()
    if (!items.length) return
    const currentIndex = items.findIndex((el) => el.getAttribute('aria-checked') === 'true')
    focusMenuItem(items, currentIndex >= 0 ? currentIndex : 0)
  })
}

/** 切换菜单信息 */
function toggleMenu() {
  if (open.value) {
    open.value = false
    focusTrigger()
  } else {
    openMenu()
  }
}

/** choose信息 */
function choose(value) {
  setMode(value)
  open.value = false
  focusTrigger()
}

/** 菜单内方向键导航：↑↓ 循环、Home/End 跳转首尾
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
    focusMenuItem(items, next)
  } else if (event.key === 'Home') {
    event.preventDefault()
    focusMenuItem(items, 0)
  } else if (event.key === 'End') {
    event.preventDefault()
    focusMenuItem(items, items.length - 1)
  } else if (event.key === 'Tab') {
    event.preventDefault()
    open.value = false
    focusTrigger()
  }
}

/** Esc 关闭菜单、点组件外关闭 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  open.value = false
  triggerRef.value?.focus({ preventScroll: true })
}

/** DocumentPointerdown信息 */
function onDocumentPointerdown(event) {
  if (rootRef.value && !rootRef.value.contains(event.target)) open.value = false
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
</script>

<template>
  <div ref="rootRef" class="theme-toggle">
    <button
      :id="triggerId"
      ref="triggerRef"
      type="button"
      class="theme-trigger"
      :aria-expanded="open"
      aria-haspopup="menu"
      :aria-controls="menuId"
      :title="`主题：${current.label}`"
      aria-label="切换主题"
      @click="toggleMenu"
    >
      <Transition name="theme-icon" mode="out-in">
        <AppIcon :key="resolved" :name="resolved === 'dark' ? 'moon' : 'sun'" :size="17" />
      </Transition>
    </button>

    <!-- 菜单语义（role="menu" 只包三档选项）：与 ChatView 人格菜单同一套交互 —— -->
    <Transition name="theme-pop">
      <div
        v-if="open"
        :id="menuId"
        ref="menuRef"
        class="theme-menu"
        role="menu"
        aria-label="主题"
        @keydown="onMenuKeydown"
      >
        <button
          v-for="option in options"
          :key="option.value"
          type="button"
          class="theme-option"
          :class="{ active: option.value === mode }"
          role="menuitemradio"
          :aria-checked="option.value === mode"
          @click="choose(option.value)"
        >
          <AppIcon :name="option.icon" :size="15" />
          <span class="theme-option-label">{{ option.label }}</span>
          <AppIcon v-if="option.value === mode" name="check-circle" :size="14" class="theme-check" />
        </button>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.theme-toggle {
  position: relative;
  display: inline-flex;
}

/** 图标按钮与"退出"同一档高度（32px），不跟主行动点抢位置 */
.theme-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.theme-trigger:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.theme-trigger[aria-expanded='true'] {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

/** 日/月图标切换：小幅翻转淡化，不改变按钮尺寸 */
.theme-icon-enter-active,
.theme-icon-leave-active {
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.theme-icon-enter-from {
  opacity: 0;
  transform: rotate(-35deg) scale(0.8);
}

.theme-icon-leave-to {
  opacity: 0;
  transform: rotate(35deg) scale(0.8);
}

/** 浮层：唯一允许用 --shadow-overlay 的场景之一（与模态、抽屉同档） */
.theme-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: var(--z-menu);
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 176px;
  padding: 6px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
}

.theme-option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.theme-option:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

/** 选中态用浅底 + 墨字 + 勾；主色留给主行动点 */
.theme-option.active {
  background: var(--color-bg-subtle);
  color: var(--color-text);
  font-weight: var(--weight-medium);
}

.theme-option-label {
  flex: 1;
  min-width: 0;
}

.theme-check {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.theme-option.active .theme-check {
  color: var(--color-text);
}

.theme-pop-enter-active,
.theme-pop-leave-active {
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.theme-pop-enter-from,
.theme-pop-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

@media (prefers-reduced-motion: reduce) {
  .theme-pop-enter-active,
  .theme-pop-leave-active {
    transition: none;
  }
}
</style>
