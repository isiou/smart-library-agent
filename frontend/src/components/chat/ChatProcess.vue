<script setup>
/**
 * 统一的「过程」条：把模型的思考与工具调用收敛成一条可折叠的时间线。
 *
 * 设计目标（对齐主流对话产品）：
 * - 默认收起成一行摘要（`已完成思考 · 用时 15 秒 · 检索 2 次 · 参考 5 条`），
 *   答案才是主角，过程不该占屏；
 * - 展开是一条竖向时间线：思考段落弱化处理，工具步骤只给「图标 + 动作 + 结果计数」；
 * - 绝不渲染工具的原始返回：那是给模型的检索上下文（带 `[参考 N] (相关度)` 之类
 *   内部标记），端给用户既难懂又泄露实现。检索到的东西由答案正文下方的「参考来源」承载。
 *
 * 流式与历史回放共用本组件：`steps` 由调用方归一化成
 * `[{type:'reasoning', text}]` / `[{type:'tool', call}]`。折叠规则：进行中自动展开、
 * 回答开始后自动收起、用户手动操作过就不再自动干预。
 */
import { computed, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import { useAutoScroll } from '../../composables/useAutoScroll'
import { toolMeta } from '../../utils/toolMeta'

const props = defineProps({
  steps: { type: Array, default: () => [] },
  /** 思考/检索是否仍在进行（回答还没开始）。 */
  active: { type: Boolean, default: false },
  /** 用时（秒）；进行中为 null。 */
  seconds: { type: Number, default: null },
  /** 本轮结构化引用条数，用于摘要里的「参考 N 条」。 */
  citationCount: { type: Number, default: 0 },
})

const manualOpen = ref(null)
const open = computed(() => (manualOpen.value !== null ? manualOpen.value : props.active))

function toggle() {
  manualOpen.value = !open.value
}

// 步骤追加/文字增长时跟随到底部；用户向上翻看时不打断。展开时强制回到底部。
const { scrollRef, onScroll, scrollToBottom } = useAutoScroll(() => props.steps, { deep: true })
watch(
  open,
  (value) => {
    // 只有流式进行中展开才跳到底部跟随；回看已完成的过程应从顶部读起，
    // 否则一展开就被滚到底、开头的思考被切在视野上方。
    if (value && props.active) scrollToBottom(true)
  },
  { flush: 'post' },
)

const hasReasoning = computed(() => props.steps.some((s) => s.type === 'reasoning'))
const toolCount = computed(() => props.steps.filter((s) => s.type === 'tool').length)

const label = computed(() => {
  if (props.active) return toolCount.value > 0 ? '正在检索资料…' : '正在思考…'
  // 没开深度思考时只有工具步骤，别说「已完成思考」—— 那时它只是查了资料。
  const parts = [hasReasoning.value ? '已完成思考' : toolCount.value ? '已查阅资料' : '已完成']
  if (hasReasoning.value && props.seconds) parts.push(`用时 ${props.seconds} 秒`)
  if (toolCount.value) parts.push(`检索 ${toolCount.value} 次`)
  if (props.citationCount) parts.push(`参考 ${props.citationCount} 条`)
  return parts.join(' · ')
})

/**
 * 工具步骤的一句话结果。摘要由后端随 `tool_result` 帧下发并落库，
 * 前端不保留工具原始返回（那是含内部标记的模型上下文）。
 */
function toolSummary(call) {
  if (call.status === 'running') return toolMeta(call.tool).progress
  if (typeof call.summary === 'string' && call.summary) return call.summary
  return '已完成'
}

function measuredHeight(el) {
  return `${el.getBoundingClientRect().height || el.scrollHeight}px`
}

// 用高度过渡代替 v-if 的瞬间增删：展开时从 0 长到内容高度，收起时反向收回。
function onBodyEnter(el) {
  const height = measuredHeight(el)
  el.style.height = '0px'
  el.style.opacity = '0'
  el.style.overflow = 'hidden'
  requestAnimationFrame(() => {
    el.style.height = height
    el.style.opacity = '1'
  })
}

function onBodyAfterEnter(el) {
  el.style.height = ''
  el.style.opacity = ''
  el.style.overflow = ''
}

function onBodyLeave(el) {
  el.style.height = measuredHeight(el)
  el.style.opacity = '1'
  el.style.overflow = 'hidden'
  requestAnimationFrame(() => {
    el.style.height = '0px'
    el.style.opacity = '0'
  })
}

function onBodyAfterLeave(el) {
  el.style.height = ''
  el.style.opacity = ''
  el.style.overflow = ''
}
</script>

<template>
  <div v-if="steps.length" class="process" :class="{ active }">
    <button class="process-head" type="button" :aria-expanded="open" @click="toggle">
      <span class="process-icon">
        <AppIcon :name="active ? 'loader' : 'target'" :size="14" />
      </span>
      <span class="process-label">{{ label }}</span>
      <span class="process-caret" :class="{ open }" aria-hidden="true">›</span>
    </button>

    <Transition
      name="process-drop"
      @enter="onBodyEnter"
      @after-enter="onBodyAfterEnter"
      @leave="onBodyLeave"
      @after-leave="onBodyAfterLeave"
    >
      <ol v-if="open" ref="scrollRef" class="process-body" @scroll="onScroll">
        <li
          v-for="(step, i) in steps"
          :key="i"
          class="process-step"
          :class="{
            failed: step.type === 'tool' && step.call?.status === 'failed',
            running: step.type === 'tool' && step.call?.status === 'running',
          }"
        >
          <span
            class="process-dot"
            :class="{ tool: step.type === 'tool', thinking: step.type === 'reasoning' }"
          >
            <AppIcon v-if="step.type === 'tool'" :name="toolMeta(step.call.tool).icon" :size="12" />
            <span v-else class="process-dot-inner" aria-hidden="true"></span>
          </span>
          <p v-if="step.type === 'reasoning'" class="process-reasoning">{{ step.text }}</p>
          <div v-else class="process-tool">
            <span class="process-tool-label">{{ toolMeta(step.call.tool).label }}</span>
            <span class="process-tool-summary">{{ toolSummary(step.call) }}</span>
          </div>
        </li>
      </ol>
    </Transition>
  </div>
</template>

<style scoped>
.process {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
}

/* 页眉：一行低调的 ghost 文案，不铺满、不加底色 —— 铺满会变成一条几乎没内容的横条。 */
.process-head {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  width: fit-content;
  max-width: 100%;
  margin-left: -8px;
  padding: 4px 8px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.process-head:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.process-head:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.process-icon {
  display: inline-flex;
  color: var(--color-primary-text);
  flex-shrink: 0;
  transition: color var(--transition-fast);
}

.process-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.process.active .process-label {
  color: var(--color-text-secondary);
}

.process-caret {
  flex-shrink: 0;
  color: var(--color-text-faint);
  font-size: var(--text-base);
  line-height: 1;
  transform: rotate(90deg);
  transition: transform var(--transition-fast);
}

.process-caret.open {
  transform: rotate(-90deg);
}

/* 展开体：每个步骤自带一段轨道，圆点压在轨道顶端。 */
.process-drop-enter-active,
.process-drop-leave-active {
  transition:
    height var(--duration-normal) var(--ease-standard),
    opacity 160ms ease;
}

.process-body {
  list-style: none;
  margin: 0;
  padding: 2px 0 2px 2px;
  width: 100%;
  display: flex;
  flex-direction: column;
  max-height: 320px;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: thin;
}

.process-step {
  position: relative;
  display: flex;
  align-items: flex-start;
  min-width: 0;
  padding: 0 0 14px 34px;
}

.process-step:last-child {
  padding-bottom: 0;
}

/* 轨道从圆点下方接出，最后一项不再向下延伸。 */
.process-step::before {
  content: '';
  position: absolute;
  left: 8.5px;
  top: 19px;
  bottom: 0;
  width: 1px;
  background: var(--color-border);
}

.process-step:last-child::before {
  display: none;
}

/* 统一的 18px 图标槽：思考与工具共用，轨道从正中穿过。 */
.process-dot {
  position: absolute;
  left: 0;
  top: 1px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
}

/* 思考与工具统一使用主题蓝色；只有失败才切换到错误色。 */
.process-dot.thinking {
  background: var(--color-primary-light);
  border: 1px solid color-mix(in srgb, var(--color-primary) 18%, transparent);
}

.process-dot.tool {
  background: var(--color-primary-light);
  border: 1px solid color-mix(in srgb, var(--color-primary) 18%, transparent);
  color: var(--color-primary-text);
}

.process-dot-inner {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--color-primary-text);
}

.process-step.running .process-dot.tool {
  background: var(--color-primary-light);
  border-color: color-mix(in srgb, var(--color-primary) 35%, transparent);
  color: var(--color-primary-text);
  animation: process-pulse 1.8s var(--ease-standard) infinite;
}

@keyframes process-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 color-mix(in srgb, var(--color-primary) 24%, transparent);
  }

  60% {
    box-shadow: 0 0 0 4px transparent;
  }
}

.process-reasoning {
  flex: 1;
  min-width: 0;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-loose);
  /* 思考是模型的原始推理，保留它自己的换行；弱化到次要层级 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.process-tool {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 18px;
  align-items: baseline;
  gap: 6px;
}

.process-tool-label {
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
  flex-shrink: 0;
}

.process-tool-summary {
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 动作与结果之间用弱分隔点，不再依赖两个灰阶硬拼。 */
.process-tool-summary::before {
  content: '·';
  margin-right: 6px;
  color: var(--color-text-faint);
}

/* 没有被补足的失败步骤仍然要显示；只把动作名与图标染成错误色，摘要保持弱化。 */
.process-step.failed .process-tool-label {
  color: var(--color-error-text);
}

.process-step.failed .process-dot.tool {
  background: var(--color-error-bg);
  border-color: transparent;
  color: var(--color-error-text);
}
</style>
