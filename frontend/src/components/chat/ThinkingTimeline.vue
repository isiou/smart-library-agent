<script setup>
/**
 * 深度思考的**过程时间线**。
 *
 * 参考主流对话产品的效果：思考与工具调用按**发生顺序**排成一条带竖线的时间线，
 * 而不是把「思考」和「工具卡片」分成两块各说各话。
 * 用户看到的是「先想了什么 → 查了什么 → 又想了什么 → 再查什么」，
 * 这正是模型实际在做的事。
 *
 * 折叠规则与 `ReasoningBlock` 一致：进行中自动展开，回答开始后自动收起，
 * 用户手动操作过就不再自动干预。
 */
import { computed, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import { useAutoScroll } from '../../composables/useAutoScroll'
import { toolMeta } from '../../utils/toolMeta'

const props = defineProps({
  /** `[{type:'reasoning', text}]` 或 `[{type:'tool', call}]`，按发生顺序。 */
  steps: { type: Array, default: () => [] },
  /** 思考/检索是否仍在进行（回答还没开始）。 */
  active: { type: Boolean, default: false },
  /** 用时（秒）；进行中为 null。 */
  seconds: { type: Number, default: null },
})

const manualOpen = ref(null)
const open = computed(() => (manualOpen.value !== null ? manualOpen.value : props.active))

watch(
  () => props.active,
  (active) => {
    if (!active && manualOpen.value === null) manualOpen.value = null
  },
)

function toggle() {
  manualOpen.value = !open.value
}

// 步骤追加/文字增长时跟随到底部；用户向上翻看时不打断。
const { scrollRef, onScroll, scrollToBottom } = useAutoScroll(() => props.steps, { deep: true })
watch(
  open,
  (value) => {
    if (value) scrollToBottom(true)
  },
  { flush: 'post' },
)

/** 时间线里有没有工具步骤 —— 有就说「正在检索」，只有思考就说「正在思考」。 */
const hasToolStep = computed(() => props.steps.some((s) => s.type === 'tool'))

const label = computed(() => {
  if (props.active) return hasToolStep.value ? '正在检索资料…' : '正在思考…'
  if (props.seconds) return `已思考（用时 ${props.seconds} 秒）`
  return '已思考'
})

/** 工具步骤的一句话结果，与 `ToolCallCard` 的 summary 保持同一口径。 */
function toolSummary(call) {
  if (call.status === 'running') return toolMeta(call.tool).progress
  const text = typeof call.content === 'string' ? call.content : ''
  const count = (text.match(/(?:^|\n)-\s*《/g) || []).length
  if (count) return `找到 ${count} 条结果`
  return '已完成'
}

const expandedTool = ref(null)

function toggleTool(call) {
  expandedTool.value = expandedTool.value === call ? null : call
}
</script>

<template>
  <div v-if="steps.length" class="timeline" :class="{ active }">
    <button class="timeline-head" type="button" :aria-expanded="open" @click="toggle">
      <span class="timeline-icon">
        <AppIcon v-if="active" name="loader" :size="14" />
        <AppIcon v-else name="target" :size="14" />
      </span>
      <span class="timeline-label">{{ label }}</span>
      <span class="timeline-caret" :class="{ open }" aria-hidden="true">›</span>
    </button>

    <ol v-if="open" ref="scrollRef" class="timeline-body" @scroll="onScroll">
      <li v-for="(step, i) in steps" :key="i" class="timeline-step" :class="step.type">
        <!-- 思考段落：圆形小点 + 正文 -->
        <template v-if="step.type === 'reasoning'">
          <span class="dot" aria-hidden="true"></span>
          <p class="step-text">{{ step.text }}</p>
        </template>

        <!-- 工具步骤：图标 + 一行结果，可展开看详情 -->
        <template v-else>
          <span class="dot tool-dot" aria-hidden="true">
            <AppIcon :name="toolMeta(step.call.tool).icon" :size="13" />
          </span>
          <div class="step-tool">
            <button class="step-tool-head" type="button" @click="toggleTool(step.call)">
              <span class="step-tool-label">{{ toolMeta(step.call.tool).label }}</span>
              <span class="step-tool-summary">{{ toolSummary(step.call) }}</span>
              <span v-if="step.call.status === 'running'" class="step-spinner" aria-hidden="true"></span>
            </button>
            <pre v-if="expandedTool === step.call && step.call.content" class="step-tool-detail">{{
              step.call.content
            }}</pre>
          </div>
        </template>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.timeline {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
}

/* 页眉不铺满、不加底色：铺满会变成一条几乎没有内容的横条 */
.timeline-head {
  display: inline-flex;
  align-items: center;
  gap: 6px;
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

.timeline-head:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.timeline-head:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.timeline-icon {
  display: inline-flex;
  color: var(--color-primary);
  flex-shrink: 0;
}

.timeline.active .timeline-icon {
  animation: timeline-spin 1.1s linear infinite;
}

@keyframes timeline-spin {
  to {
    transform: rotate(360deg);
  }
}

.timeline-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline-caret {
  flex-shrink: 0;
  font-size: 15px;
  line-height: 1;
  transform: rotate(90deg);
  transition: transform var(--transition-fast);
}

.timeline-caret.open {
  transform: rotate(-90deg);
}

/* 时间线本体：一条竖线 + 每个步骤一个标记 */
.timeline-body {
  list-style: none;
  margin: 0;
  padding: 0 0 0 10px;
  width: 100%;
  border-left: 2px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 340px;
  overflow-y: auto;
  scrollbar-width: thin;
}

.timeline-step {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding-left: 2px;
}

.dot {
  flex-shrink: 0;
  width: 6px;
  height: 6px;
  margin-top: 8px;
  border-radius: 50%;
  background: var(--color-border);
}

/* 工具步骤的标记换成图标，一眼看出「这一步是在查东西」 */
.tool-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  margin-top: 1px;
  margin-left: -8px;
  border-radius: 50%;
  background: var(--color-bg-subtle);
  color: var(--color-primary);
}

.step-text {
  flex: 1;
  min-width: 0;
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.7;
  /* 思考是模型的原始推理，保留它自己的换行 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.step-tool {
  flex: 1;
  min-width: 0;
}

.step-tool-head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 2px 0;
  border: none;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
}

.step-tool-head:hover .step-tool-label {
  color: var(--color-text);
}

.step-tool-label {
  font-weight: 500;
}

.step-tool-summary {
  color: var(--color-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.step-spinner {
  flex-shrink: 0;
  width: 10px;
  height: 10px;
  border: 2px solid var(--color-primary-light);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: timeline-spin 0.9s linear infinite;
}

.step-tool-detail {
  max-height: 200px;
  overflow: auto;
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

@media (prefers-reduced-motion: reduce) {
  .timeline.active .timeline-icon,
  .step-spinner {
    animation: none;
  }
}
</style>
