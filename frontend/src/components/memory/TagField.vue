<script setup>
/**
 * 可增删的标签输入：用于偏好作者、体裁与语言。
 */
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  placeholder: { type: String, default: '输入内容' },
  ariaLabel: { type: String, default: '' },
  suggestions: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue'])

const draft = ref('')

function add(value = draft.value) {
  const item = String(value || '').trim()
  if (!item) return
  if (!props.modelValue.includes(item)) emit('update:modelValue', [...props.modelValue, item])
  draft.value = ''
}

function remove(index) {
  emit(
    'update:modelValue',
    props.modelValue.filter((_, i) => i !== index),
  )
}
</script>

<template>
  <div class="tag-field">
    <div v-if="modelValue.length" class="tag-list">
      <span v-for="(tag, index) in modelValue" :key="tag" class="tag-chip">
        {{ tag }}
        <button type="button" class="tag-remove" :aria-label="`移除 ${tag}`" @click="remove(index)">
          <AppIcon name="x" :size="11" />
        </button>
      </span>
    </div>
    <div class="tag-input-row">
      <input
        v-model="draft"
        class="form-input"
        :placeholder="placeholder"
        :aria-label="ariaLabel || placeholder"
        maxlength="50"
        @keydown.enter.prevent="add()"
      />
      <button class="btn btn-secondary btn-sm" type="button" :disabled="!draft.trim()" @click="add()">
        添加
      </button>
    </div>
    <div v-if="suggestions.length" class="tag-suggestions">
      <button
        v-for="item in suggestions"
        :key="item"
        class="tag-suggestion"
        type="button"
        :disabled="modelValue.includes(item)"
        @click="add(item)"
      >
        {{ item }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.tag-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 3px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.tag-remove {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
}

/* 视觉 16px，命中区扩到 24px。 */
.tag-remove::before {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: var(--radius-full);
}

.tag-remove:hover {
  background: var(--color-error-bg);
  /* 与 .attach-del:hover 同款：错误底色上的前景用 --color-error-text，
     亮色下 --color-error 只有 4.4:1，达不到 4.5:1。 */
  color: var(--color-error-text);
}

.tag-input-row {
  display: flex;
  gap: var(--space-2);
}

.tag-input-row .form-input {
  flex: 1;
  min-width: 0;
}

.tag-suggestions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.tag-suggestion {
  padding: 2px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.tag-suggestion:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.tag-suggestion:disabled {
  opacity: 0.45;
  cursor: default;
}
</style>
