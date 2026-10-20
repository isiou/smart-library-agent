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

const hasToolStep = computed(() => props.steps.some((s) => s.type === 'tool'))
const hasReasoning = computed(() => props.steps.some((s) => s.type === 'reasoning'))
const toolCount = computed(() => props.steps.filter((s) => s.type === 'tool').length)

const label = computed(() => {
  if (props.active) return hasToolStep.value ? '正在检索资料…' : '正在思考…'
  // 没开深度思考时只有工具步骤，别说「已完成思考」—— 那时它只是查了资料。
  const parts = [hasReasoning.value ? '已完成思考' : toolCount.value ? '已查阅资料' : '已完成']
  if (hasReasoning.value && props.seconds) parts.push(`用时 ${props.seconds} 秒`)
  if (toolCount.value) parts.push(`检索 ${toolCount.value} 次`)
  if (props.citationCount) parts.push(`参考 ${props.citationCount} 条`)
  return parts.join(' · ')
})

/**
 * 工具步骤的一句话结果。只从返回文本里数信息（条数 / 是否落空 / 是否失败），
 * 绝不把原文本本身端出来。
 */
function toolSummary(call) {
  if (call.status === 'running') return toolMeta(call.tool).progress
  // 摘要的单一来源在后端（随 tool_result 帧 / 落库的 tool_steps），优先用它。
  if (typeof call.summary === 'string' && call.summary) return call.summary
  const text = typeof call.content === 'string' ? call.content : ''
  const trimmed = text.trim()
  if (/^(Error:|.*(?:失败|无法记录|无法保存|未能完成))/.test(trimmed)) return '本次未能完成'
  if (/未找到|没有找到|暂无|未发现/.test(text)) return '没有找到匹配内容'
  const count = (text.match(/(?:^|\n)-\s*《/g) || []).length
  if (count) return `找到 ${count} 条结果`
  return '已完成'
}
</script>

<template>
  <div v-if="steps.length" class="process" :class="{ active }">
    <button class="process-head" type="button" :aria-expanded="open" @click="toggle">
      <span class="process-icon" :class="{ spin: active }">
        <AppIcon :name="active ? 'loader' : 'target'" :size="14" />
      </span>
      <span class="process-label">{{ label }}</span>
      <span class="process-caret" :class="{ open }" aria-hidden="true">›</span>
    </button>

    <ol v-if="open" ref="scrollRef" class="process-body" @scroll="onScroll">
      <li v-for="(step, i) in steps" :key="i" class="process-step" :class="step.type">
        <span class="process-dot" :class="{ tool: step.type === 'tool' }">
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
  color: var(--color-primary);
  flex-shrink: 0;
}

.process-icon.spin {
  animation: process-spin 0.9s linear infinite;
}

@keyframes process-spin {
  to {
    transform: rotate(360deg);
  }
}

.process-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.process-caret {
  flex-shrink: 0;
  font-size: 15px;
  line-height: 1;
  transform: rotate(90deg);
  transition: transform var(--transition-fast);
}

.process-caret.open {
  transform: rotate(-90deg);
}

/* 展开体：一条竖线 + 每个步骤一个标记。 */
.process-body {
  list-style: none;
  margin: 0;
  padding: 2px 0 2px 14px;
  width: 100%;
  border-left: 2px solid var(--color-border-light);
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 320px;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: thin;
}

.process-step {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
}

/* 统一的 20px 图标槽：思考与工具共用，竖向对齐。用正常流而不是负外边距 ——
   负边距会把图标甩到滚动容器的裁切框外（overflow-y:auto 会连带裁掉横向溢出），
   图标就被切成左边一条细缝。 */
.process-dot {
  flex: 0 0 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  margin-top: 1px;
  border-radius: 50%;
}

.process-dot.tool {
  background: var(--color-bg-subtle);
  color: var(--color-primary);
}

.process-dot-inner {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-border);
}

.process-reasoning {
  flex: 1;
  min-width: 0;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: 1.7;
  /* 思考是模型的原始推理，保留它自己的换行；弱化到次要层级 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.process-tool {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: baseline;
  gap: 8px;
}

.process-tool-label {
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  flex-shrink: 0;
}

.process-tool-summary {
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (prefers-reduced-motion: reduce) {
  .process-icon.spin {
    animation: none;
  }
}
</style>
