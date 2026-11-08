<script setup>
/**
 * 管理端表单弹窗。外壳走 BaseModal（`role="dialog"` / `aria-modal` / Esc /
 * Tab 焦点陷阱与归还都由它负责），这里只做字段渲染与草稿回填。
 */
import { computed, ref, watch } from 'vue'

import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  title: { type: String, default: '' },
  fields: { type: Array, default: () => [] },
  initialData: { type: Object, default: () => ({}) },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['close', 'save'])

const form = ref({})

const canSave = computed(() =>
  props.fields.every((f) => !f.required || String(form.value[f.key] ?? '').trim()),
)

// 保存按钮禁用时要说清缺什么：只把按钮变灰，用户不知道是哪一项没填。
const missingRequired = computed(() =>
  props.fields
    .filter((f) => f.required && !String(form.value[f.key] ?? '').trim())
    .map((f) => f.label),
)

watch(
  () => props.show,
  (val) => {
    if (val) {
      const data = {}
      for (const f of props.fields) {
        const fallback = f.type === 'select' ? (f.options?.[0]?.value ?? '') : ''
        data[f.key] = props.initialData[f.key] ?? fallback
      }
      form.value = data
    }
  },
)

function handleSave() {
  emit('save', { ...form.value })
}
</script>

<template>
  <BaseModal
    v-if="show"
    :title="title"
    max-width="640px"
    :describedby="error ? 'admin-form-error' : ''"
    @close="emit('close')"
  >
    <div class="form-body">
      <div v-for="f in fields" :key="f.key" class="form-group">
        <label :for="`admin-field-${f.key}`">
          {{ f.label }}
          <span v-if="f.required" class="required-mark" aria-hidden="true">*</span>
        </label>

        <input
          v-if="f.type === 'text'"
          :id="`admin-field-${f.key}`"
          v-model="form[f.key]"
          class="form-input"
          :aria-required="f.required || undefined"
          :placeholder="f.placeholder || ''"
        />

        <select
          v-else-if="f.type === 'select'"
          :id="`admin-field-${f.key}`"
          v-model="form[f.key]"
          class="form-select"
          :aria-required="f.required || undefined"
        >
          <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>

        <input
          v-else-if="f.type === 'date'"
          :id="`admin-field-${f.key}`"
          v-model="form[f.key]"
          type="date"
          class="form-input"
          :aria-required="f.required || undefined"
        />

        <textarea
          v-else-if="f.type === 'textarea'"
          :id="`admin-field-${f.key}`"
          v-model="form[f.key]"
          class="form-textarea"
          :rows="f.rows || 8"
          :aria-required="f.required || undefined"
          :placeholder="f.placeholder || ''"
        />
      </div>
    </div>

    <p v-if="!canSave" class="form-hint" role="status">
      还需填写：{{ missingRequired.join('、') }}
    </p>

    <div v-if="error" id="admin-form-error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="16" />
        <span>{{ error }}</span>
      </span>
    </div>

    <div class="modal-actions">
      <button class="btn btn-secondary" @click="emit('close')">取消</button>
      <button class="btn btn-primary" :disabled="loading || !canSave" @click="handleSave">
        {{ loading ? '保存中…' : '保存' }}
      </button>
    </div>
  </BaseModal>
</template>

<style scoped>
.form-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

/* `.actions` 那条右对齐 + space-3 的定义已在 style.css；这里多一条分隔线与大一号的上间距，
   是表单弹窗特有的，所以用组件自己的类名，不再重定义共享选择器。 */
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}
</style>
