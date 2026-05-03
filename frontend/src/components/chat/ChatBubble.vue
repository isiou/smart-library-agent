<script setup>
import { computed, ref } from 'vue'
import StreamingText from './StreamingText.vue'
import ToolCallCard from './ToolCallCard.vue'
import StepIndicator from './StepIndicator.vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  message: { type: Object, required: true },
  isStreaming: { type: Boolean, default: false },
  streamText: { type: String, default: '' },
  toolCalls: { type: Array, default: () => [] },
  ragSources: { type: Array, default: null },
  currentStep: { type: Object, default: null },
})

const isUser = computed(() => props.message.role === 'user')
const sources = computed(() => props.message.sources || props.ragSources)
const allToolCalls = computed(() =>
  props.toolCalls.length > 0 ? props.toolCalls : props.message.toolCalls || [],
)

// Collapsible source detail
const expandedSource = ref(null)
</script>

<template>
  <div class="chat-bubble" :class="{ user: isUser }">
    <div class="bubble-avatar">
      <AppIcon v-if="isUser" name="user" :size="18" />
      <AppIcon v-else name="bot" :size="18" />
    </div>
    <div class="bubble-body">
      <!-- Step indicator (assistant only) -->
      <StepIndicator v-if="!isUser && currentStep" :step="currentStep" />

      <div v-if="allToolCalls.length > 0" class="tool-calls-container">
        <ToolCallCard
          v-for="(tc, idx) in allToolCalls"
          :key="idx"
          :tool-name="tc.tool"
          :result="tc.status === 'running' ? '执行中...' : tc.content"
          :running="tc.status === 'running'"
        />
      </div>
      <div v-if="isStreaming && streamText" class="bubble-text streaming">
        <StreamingText :text="streamText" />
      </div>
      <div v-else-if="!isStreaming && message.content" class="bubble-text" :class="{ user: isUser }">
        {{ message.content }}
      </div>

      <!-- Source citations (assistant only, collapsible) -->
      <div v-if="!isUser && sources && sources.length > 0" class="sources-section">
        <div class="sources-label">参考来源</div>
        <div class="sources-list">
          <button
            v-for="(src, i) in sources"
            :key="i"
            class="source-chip"
            :class="{ expanded: expandedSource === i }"
            @click="expandedSource = expandedSource === i ? null : i"
          >
            <AppIcon name="file-text" :size="12" />
            <span>来源 {{ src.index || i + 1 }}</span>
            <span class="source-score">{{ ((src.score || 0) * 100).toFixed(0) }}%</span>
            <span v-if="expandedSource === i" class="source-detail">
              · 分类: {{ src.category || '-' }} · 来源: {{ src.source || '-' }}
            </span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat-bubble {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  animation: fadeIn var(--transition-normal) ease;
}
.chat-bubble.user {
  flex-direction: row-reverse;
}
.bubble-avatar {
  width: 34px;
  height: 34px;
  border-radius: var(--radius-full);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  color: var(--color-text-secondary);
}
.chat-bubble.user .bubble-avatar {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: #fff;
}
.bubble-body {
  max-width: 72%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tool-calls-container {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.bubble-text {
  padding: 10px 16px;
  border-radius: var(--radius-lg);
  font-size: var(--text-base);
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--color-bg);
  color: var(--color-text);
  border-bottom-left-radius: var(--radius-sm);
}
.bubble-text.user {
  background: var(--color-primary);
  color: #fff;
  border-bottom-left-radius: var(--radius-lg);
  border-bottom-right-radius: var(--radius-sm);
}
.bubble-text.streaming {
  background: var(--color-bg);
  border-bottom-left-radius: var(--radius-sm);
}

.sources-section {
  margin-top: 2px;
}
.sources-label {
  font-size: 10px;
  font-weight: 600;
  color: var(--color-text-muted);
  margin-bottom: 4px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.sources-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  background: transparent;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  font-size: 11px;
  color: var(--color-text-muted);
  cursor: pointer;
  transition: all var(--transition-fast);
}
.source-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-light);
}
.source-chip.expanded {
  color: var(--color-text);
  border-color: var(--color-text-muted);
  background: var(--color-surface);
}
.source-score {
  color: var(--color-text-muted);
}
.source-detail {
  animation: fadeIn var(--transition-fast) ease;
}

@media (max-width: 767px) {
  .bubble-body {
    max-width: 85%;
  }
}
</style>
