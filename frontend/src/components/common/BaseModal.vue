<script>
/** 模块级状态：弹窗可以叠着开（抽展之上再弹确认框），Esc 与 Tab 只归最上面那一层管 */
const openModals = []
let lockDepth = 0
let previousBodyOverflow = ''
let previousBodyPadding = ''

/** lockBackground信息 */
function lockBackground() {
  if (lockDepth === 0) {
    previousBodyOverflow = document.body.style.overflow
    previousBodyPadding = document.body.style.paddingRight
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth
    if (scrollbarWidth > 0) document.body.style.paddingRight = `${scrollbarWidth}px`
    document.body.style.overflow = 'hidden'
    document.getElementById('app')?.setAttribute('inert', '')
  }
  lockDepth += 1
}

/** unlockBackground信息 */
function unlockBackground() {
  lockDepth = Math.max(0, lockDepth - 1)
  if (lockDepth === 0) {
    document.body.style.overflow = previousBodyOverflow
    document.body.style.paddingRight = previousBodyPadding
    document.getElementById('app')?.removeAttribute('inert')
  }
}

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

/** 隐藏元素调 `focus()` 是静默失败，所以要先把它们筛掉 */
function focusableWithin(root) {
  return Array.from(root.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
    (el) => el.offsetWidth > 0 || el.offsetHeight > 0 || el.getClientRects().length > 0,
  )
}
</script>

<script setup>
/** 弹窗外壳（Teleport 到 body） */
import { onBeforeUnmount, onMounted, ref } from 'vue'

import AppIcon from './AppIcon.vue'

defineProps({
  /** 可选标题：提供后作为 aria-label */
  title: { type: String, default: '' },
  /** 调用方自己渲染头部（如 `ModalShell` 的固定头部） */
  headerless: { type: Boolean, default: false },
  /** center（默认）/ right：right 为贴右满高的抽展形态 */
  align: { type: String, default: 'center' },
  /** 面板最大宽度（CSS 值） */
  maxWidth: { type: String, default: '' },
  /** 面板主题类名，供页面级主题（如数字人文暖色）覆盖 */
  panelClass: { type: String, default: '' },
  /** 正文描述元素的 id，供读屏关联 `aria-describedby` */
  describedby: { type: String, default: '' },
  /** 面板不留内边距、不自己滚动，交给插槽内容排版 */
  flush: { type: Boolean, default: false },
})

const emit = defineEmits(['close'])

const panelRef = ref(null)
/** 自己在 `openModals` 栈里的身份令牌：只有栈顶那个实例接管 Esc 与 Tab */
const token = {}
let restoreTarget = null

/** 捕获阶段监听，并用 `stopPropagation` 吃掉 Esc
 * @param e 参数值
 */
function onKeydown(e) {
  if (openModals[openModals.length - 1] !== token) return
  if (e.key === 'Escape') {
    e.stopPropagation()
    emit('close')
    return
  }
  if (e.key !== 'Tab') return
  const panel = panelRef.value
  if (!panel) return
  const items = focusableWithin(panel)
  if (!items.length) {
    e.preventDefault()
    return
  }
  const first = items[0]
  const last = items[items.length - 1]
  const active = document.activeElement
  if (!panel.contains(active)) {
    e.preventDefault()
    ;(e.shiftKey ? last : first).focus()
    return
  }
  if (e.shiftKey && active === first) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && active === last) {
    e.preventDefault()
    first.focus()
  }
}

onMounted(() => {
  restoreTarget = document.activeElement
  openModals.push(token)
  document.addEventListener('keydown', onKeydown, true)
  lockBackground()
  const panel = panelRef.value
  if (panel) {
    const items = focusableWithin(panel)
    // 没有可聚焦子元素时落在面板本体上（面板带 tabindex="-1"）
    ;(items[0] ?? panel).focus({ preventScroll: true })
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown, true)
  const at = openModals.indexOf(token)
  if (at >= 0) openModals.splice(at, 1)
  unlockBackground()
  const target = restoreTarget
  restoreTarget = null
  // 触发按钮可能已经随列表一起重渲染掉了，所以要确认它还在文档里
  if (target && typeof target.focus === 'function' && document.contains(target)) {
    target.focus({ preventScroll: true })
  }
})
</script>

<template>
  <Teleport to="body">
    <div class="modal-overlay" :class="{ 'modal-overlay--right': align === 'right' }">
      <div
        ref="panelRef"
        class="modal-panel base-panel"
        :class="[
          panelClass,
          { 'base-panel--flush': flush || align === 'right', 'base-panel--right': align === 'right' },
        ]"
        role="dialog"
        aria-modal="true"
        tabindex="-1"
        :aria-label="title || undefined"
        :aria-describedby="describedby || undefined"
        :style="maxWidth ? { maxWidth } : null"
      >
        <slot v-if="!headerless" name="header">
          <header v-if="title" class="base-head">
            <h3>{{ title }}</h3>
            <button type="button" class="base-close" aria-label="关闭" @click="emit('close')">
              <AppIcon name="x" :size="16" />
            </button>
          </header>
        </slot>
        <slot />
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/** 关闭按钮普遍是绝对定位的，需要一个定位上下文 */
.base-panel {
  position: relative;
}

/** 面板本身只作为「没有可聚焦内容时」的落点与滚动容器，不该画焦点环 */
.base-panel:focus {
  outline: none;
}

/** 头部固定、只有正文滚动：面板自身不滚也不留白，高度上限交给内容（它自己的 max-height） */
.base-panel--flush {
  padding: 0;
  overflow: hidden;
  max-height: none;
  display: flex;
  flex-direction: column;
}

/** 抽展形态：贴右满高 */
.base-panel--right {
  width: 100%;
  max-width: 680px;
  height: 100%;
  border-radius: 0;
  box-shadow: var(--shadow-overlay);
}

.base-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.base-close {
  background: none;
  border: none;
  padding: 0;
  width: 32px;
  height: 32px;
  border-radius: var(--radius-full);
  color: var(--color-text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.base-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}
</style>
