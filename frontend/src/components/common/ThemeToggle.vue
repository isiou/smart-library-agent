<script setup>
/**
 * 主题切换：跟随系统 / 浅色 / 深色。
 *
 * 为什么是三档而不是一个开关：站点原本跟随系统，直接做成两态开关会把"跟随系统"
 * 这一档永久丢掉 —— 用户点过一次之后再也回不到自动。三档里前两项是明确选择，
 * 第一项交还给系统。
 *
 * 图标只表达"当前生效的是深还是浅"，因为「跟随系统」的结果本身就是一个明确值；
 * 菜单里才显示三档的选择。交互与 ChatView 的人格菜单一致：Esc 关闭、
 * 点组件外关闭、选择后焦点回到触发器。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { useThemeMode } from '../../composables/useThemeMode'

const { mode, resolved, options, setMode } = useThemeMode()

const open = ref(false)
const rootRef = ref(null)
const triggerRef = ref(null)

const current = computed(() => options.find((item) => item.value === mode.value) || options[0])

function choose(value) {
  setMode(value)
  open.value = false
  triggerRef.value?.focus({ preventScroll: true })
}

/**
 * Esc 关闭菜单、点组件外关闭。
 *
 * 必须挂在 `document` 上：触发器是 `<button>`，焦点一旦离开组件内部，
 * 挂在根元素上的 `@keydown.esc` 就收不到事件。只在打开期间监听，关闭即摘掉。
 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  open.value = false
  triggerRef.value?.focus({ preventScroll: true })
}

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
      ref="triggerRef"
      type="button"
      class="theme-trigger"
      aria-haspopup="menu"
      :aria-expanded="open"
      :title="`主题：${current.label}`"
      aria-label="切换主题"
      @click="open = !open"
    >
      <AppIcon :name="resolved === 'dark' ? 'moon' : 'sun'" :size="17" />
    </button>

    <div v-if="open" class="theme-menu" role="menu" aria-label="主题">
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
  </div>
</template>

<style scoped>
.theme-toggle {
  position: relative;
  display: inline-flex;
}

/* 图标按钮与"退出"同一档高度（32px），不跟主行动点抢位置。 */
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

/* 浮层：唯一允许用 --shadow-overlay 的场景之一（与模态、抽屉同档）。 */
.theme-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: var(--z-menu);
  min-width: 148px;
  padding: var(--space-1);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
}

.theme-option {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-align: left;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.theme-option:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

/* 选中项用墨色 + 勾，不涂橙：橙色留给主行动点。 */
.theme-option.active {
  color: var(--color-text);
  font-weight: var(--weight-medium);
}

.theme-option-label {
  flex: 1;
}

.theme-check {
  color: var(--color-text-muted);
  flex-shrink: 0;
}

@media (max-width: 560px) {
  .theme-menu {
    min-width: 132px;
  }
}
</style>
