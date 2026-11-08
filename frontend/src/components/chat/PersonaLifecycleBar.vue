<script setup>
/**
 * 虚拟馆员人格选择器与服务阶段说明（Tier 1.3 / 1.4）
 *
 * 赛题方向「（二）2 智能参考咨询与智慧馆员」要求方案包含虚拟馆员形象与人格设定、
 * 服务场景规划；「（二）3 全生命周期读者服务」要求按阶段提供服务。
 * 这个组件把两者呈现为可操作的界面，而不是埋在提示词里。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { extractErrorMessage } from '../../api/client'
import * as api from '../../api/insights'
import { useAuthStore } from '../../stores/auth'
import AppIcon from '../common/AppIcon.vue'
import { lifecycleStageHint, lifecycleStageShort } from '../../utils/displayLabels'

const props = defineProps({
  modelValue: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'update:persona-info'])

const authStore = useAuthStore()
const personas = ref([])
let defaultPersona = ''
const lifecycle = ref(null)
const open = ref(false)
const error = ref('')
const rootRef = ref(null)
const chipRef = ref(null)
const menuRef = ref(null)

// 触发器与菜单的 id 同源生成，供 aria-controls 关联；固定 id 在多实例下会冲突。
const triggerId = useId()
const menuId = useId()

function focusChip() {
  nextTick(() => chipRef.value?.focus({ preventScroll: true }))
}

const current = computed(
  () => personas.value.find((p) => p.key === props.modelValue) || personas.value[0] || null,
)

/** 菜单里的人格项（真实按钮，读屏按 menuitemradio 播报选中态）。 */
function menuItems() {
  return menuRef.value ? Array.from(menuRef.value.querySelectorAll('[role="menuitemradio"]')) : []
}

function focusMenuItem(items, index) {
  const target = items[index]
  if (target) target.focus()
}

/** 打开菜单并把焦点移入当前（或第一个）人格项。 */
function openMenu() {
  open.value = true
  nextTick(() => {
    const items = menuItems()
    if (!items.length) return
    const currentIndex = items.findIndex((el) => el.getAttribute('aria-checked') === 'true')
    focusMenuItem(items, currentIndex >= 0 ? currentIndex : 0)
  })
}

function toggleMenu() {
  if (open.value) {
    open.value = false
    focusChip()
  } else {
    openMenu()
  }
}

/**
 * 菜单内方向键导航：↑↓ 循环、Home/End 跳转首尾。
 *
 * Esc 不在这里处理：文档级 `onDocumentKeydown` 已在菜单打开期间监听并归还焦点
 * 到触发器，再挂一份会双重关闭。Tab 表示离开菜单 —— 默认 Tab 落点会随 v-if
 * 的菜单一起被移除而丢焦点，因此 preventDefault 后关闭并归还到触发器。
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
    focusChip()
  }
}

function choose(key) {
  emit('update:modelValue', key)
  emit('update:persona-info', personas.value.find((p) => p.key === key) || null)
  open.value = false
  focusChip()
}

/**
 * Esc 关闭人格菜单；点在组件外也关闭。
 *
 * 必须挂在 `document` 上：菜单触发器是 `<button>`，而 Esc 只在有焦点时才派发到
 * 组件内部；挂在根 `div` 上（`@keydown.esc`）时，焦点一旦离开这个组件就失效。
 * 只在菜单打开期间监听，关闭即摘掉。
 */
function onDocumentKeydown(event) {
  if (event.key !== 'Escape') return
  open.value = false
  focusChip()
}

function onDocumentPointerdown(event) {
  if (rootRef.value && !rootRef.value.contains(event.target)) open.value = false
}

watch(open, (isOpen) => {
  if (isOpen) {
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

/** 阶段的推导依据 —— 写清楚，便于读者与评审核对。 */
const INFERRED_LABEL = {
  grade_year: '按入学年份推导',
  grade_label: '按年级标签推导',
  role: '按身份推导',
  none: '无数据，使用通用服务',
}

function inferredLabel(from) {
  return INFERRED_LABEL[from] || '未知来源'
}

/** 阶段短名：`教师（教学科研期）` -> `教师`。
 *
 * 页头里那颗小胶囊只放得下短名，括号里的阶段特征放 tooltip。
 * 直接显示全名会让人看不懂这到底是什么（是身份？是筛选？还是服务模式？）。
 * 转换本身是纯函数，放在 `utils/displayLabels.js` 里以便单独验证。
 */
const stageShort = computed(() => lifecycleStageShort(lifecycle.value?.stage?.label))

/** 胶囊的说明文字：说清它从哪来、有什么用。 */
const stageHint = computed(() => lifecycleStageHint(lifecycle.value?.stage))

/** 拉取当前登录用户的服务阶段。失败不阻塞对话。 */
async function loadLifecycle() {
  try {
    lifecycle.value = await api.getMyLifecycle()
  } catch {
    // 游客且未登录时也会返回；失败不阻塞对话
    lifecycle.value = null
  }
}

// 阶段跟着登录身份走：换号（尤其登出）后不刷新，胶囊会一直显示上一个账号的服务阶段。
watch(
  () => authStore.user?.id || authStore.user?.username || '',
  () => {
    loadLifecycle()
  },
)

onMounted(async () => {
  try {
    const data = await api.listPersonas()
    personas.value = data.items || []
    defaultPersona = data.default || ''
    const selected =
      personas.value.find((p) => p.key === props.modelValue) ||
      personas.value.find((p) => p.key === defaultPersona) ||
      null
    if (selected && selected.key !== props.modelValue) emit('update:modelValue', selected.key)
    emit('update:persona-info', selected)
  } catch (e) {
    error.value = extractErrorMessage(e, '无法加载馆员人格')
  }
  loadLifecycle()
})
</script>

<template>
  <div ref="rootRef" class="persona-bar">
    <button
      :id="triggerId"
      ref="chipRef"
      class="persona-chip"
      :title="current?.tagline"
      :aria-expanded="open"
      aria-haspopup="menu"
      :aria-controls="menuId"
      @click="toggleMenu"
      @keydown.down.prevent="openMenu"
      @keydown.up.prevent="openMenu"
    >
      <AppIcon :name="current?.avatar || 'bot'" :size="16" />
      <span>{{ current?.name || '馆员' }}</span>
      <span class="caret">▾</span>
    </button>

    <!-- 纯展示胶囊：完整阶段文案以 sr-only 文本节点放进胶囊内容里 —— 无角色的
         div 上挂 aria-label 读屏不播报；sr-only 文本键盘/读屏均可获得。title 只服务鼠标悬停。 -->
    <div v-if="lifecycle && stageShort" class="stage-chip" :title="stageHint">
      <AppIcon name="user" :size="14" />
      <span>服务阶段 · {{ stageShort }}</span>
      <span class="sr-only">服务阶段：{{ stageShort }}。{{ stageHint }}</span>
    </div>

    <!-- 加载失败不能只藏在折叠菜单里：上提为页头可见、可关闭的提示。 -->
    <div v-if="error" class="notice-banner error persona-error" role="alert">
      <span class="banner-text">{{ error }}</span>
      <button type="button" class="notice-close" aria-label="关闭提示" @click="error = ''">
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <!-- 菜单语义：role="menu" 只包人格项；标题与阶段说明留在 menu 外，
         避免非菜单内容混进 menu 的读屏遍历。 -->
    <div v-if="open" :id="menuId" ref="menuRef" class="persona-menu" @keydown="onMenuKeydown">
      <p class="menu-title">选择馆员</p>
      <div role="menu" aria-label="馆员人格">
        <button
          v-for="p in personas"
          :key="p.key"
          class="persona-option"
          type="button"
          role="menuitemradio"
          :aria-checked="p.key === modelValue"
          :class="{ active: p.key === modelValue }"
          @click="choose(p.key)"
        >
          <div class="option-head">
            <AppIcon :name="p.avatar" :size="18" />
            <strong>{{ p.name }}</strong>
            <span class="tagline">{{ p.tagline }}</span>
          </div>
          <p class="scenarios">服务场景：{{ p.scenarios.join(' · ') }}</p>
        </button>
      </div>

      <div v-if="lifecycle" class="lifecycle-note">
        <p class="menu-title">根据当前服务阶段推荐</p>
        <ul>
          <li v-for="item in lifecycle.stage.focus" :key="item">{{ item }}</li>
        </ul>
        <p class="source">
          判定：{{ lifecycle.grade || '（未填写年级）' }} ·
          {{ inferredLabel(lifecycle.inferred_from) }}
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.persona-bar {
  position: relative;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

/* 加载失败上提为页头一行可见提示，不再藏在折叠菜单里。 */
.persona-error {
  flex: 1 0 100%;
  margin-top: var(--space-1);
  padding: 6px var(--space-3);
  font-size: var(--text-xs);
}

.persona-error .notice-close {
  display: inline-flex;
  align-items: center;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.persona-chip,
.stage-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 3px var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text);
  cursor: pointer;
  font-size: var(--text-sm);
}

.persona-chip:hover {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.stage-chip {
  cursor: default;
  color: var(--color-text-muted);
}

.caret {
  font-size: var(--text-2xs);
  opacity: 0.6;
}

.persona-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: auto;
  right: 0;
  z-index: var(--z-menu);
  width: min(380px, calc(100vw - 24px));
  max-height: 70vh;
  overflow-y: auto;
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-overlay);
}

.menu-title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-text-muted);
}

.persona-option {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--space-2);
  margin-bottom: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: transparent;
  cursor: pointer;
  color: var(--color-text);
}

.persona-option.active {
  border-color: var(--color-primary-text);
  background: var(--color-bg-subtle);
}

.option-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.tagline {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-left: auto;
  text-align: right;
}

.persona-option p {
  margin: var(--space-1) 0 0;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.lifecycle-note {
  border-top: 1px solid var(--color-border);
  padding-top: var(--space-3);
  margin-top: var(--space-2);
}

.lifecycle-note ul {
  margin: 0 0 var(--space-2);
  padding-left: var(--space-4);
  font-size: var(--text-xs);
}

.source {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: 0;
}
</style>
