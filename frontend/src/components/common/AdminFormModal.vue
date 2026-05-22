<script setup>
import { ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'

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

watch(
  () => props.show,
  (val) => {
    if (val) {
      const data = {}
      for (const f of props.fields) {
        data[f.key] = props.initialData[f.key] ?? ''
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
  <teleport to="body">
    <Transition name="modal">
      <div v-if="show" class="modal-overlay" @click.self="emit('close')">
        <div class="modal-panel" style="max-width: 640px">
          <div class="modal-header">
            <h2>{{ title }}</h2>
            <button class="modal-close-btn" @click="emit('close')">
              <AppIcon name="x" :size="14" />
            </button>
          </div>
          <div class="form-body">
            <div v-for="f in fields" :key="f.key" class="form-group">
              <label>{{ f.label }}</label>

              <template v-if="f.type === 'text'">
                <input
                  v-model="form[f.key]"
                  class="form-input"
                  :placeholder="f.placeholder || ''"
                  :list="f.options ? `list-${f.key}` : null"
                />
                <datalist v-if="f.options" :id="`list-${f.key}`">
                  <option v-for="o in f.options" :key="o.value || o" :value="o.value || o">
                    {{ o.label || o }}
                  </option>
                </datalist>
              </template>

              <select v-else-if="f.type === 'select'" v-model="form[f.key]" class="form-select">
                <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>

              <input v-else-if="f.type === 'date'" v-model="form[f.key]" type="date" class="form-input" />

              <textarea
                v-else-if="f.type === 'textarea'"
                v-model="form[f.key]"
                class="form-textarea"
                :rows="f.rows || 8"
                :placeholder="f.placeholder || ''"
              />
            </div>
          </div>

          <div v-if="error" class="status-msg error" style="margin-bottom: var(--space-3)">{{ error }}</div>

          <div class="modal-actions">
            <button class="btn btn-secondary" @click="emit('close')">取消</button>
            <button class="btn btn-primary" :disabled="loading" @click="handleSave">
              {{ loading ? '保存中...' : '保存' }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </teleport>
</template>

<style scoped>
.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-4);
}
.modal-header h2 {
  margin: 0;
  font-size: var(--text-lg);
}

.modal-close-btn {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}
.modal-close-btn:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.form-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}
</style>
