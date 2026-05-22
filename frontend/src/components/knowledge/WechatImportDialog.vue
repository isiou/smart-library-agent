<script setup>
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

defineProps({ show: { type: Boolean, default: false } })
const emit = defineEmits(['close', 'import'])

const mode = ref('url')
const url = ref('')
const title = ref('')
const content = ref('')
const importing = ref(false)

async function handleImport() {
  importing.value = true
  try {
    if (mode.value === 'url') {
      emit('import', { url: url.value, title: title.value || undefined })
    } else {
      emit('import', { title: title.value, content: content.value })
    }
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <teleport to="body">
    <Transition name="modal">
      <div v-if="show" class="modal-overlay" @click.self="emit('close')">
        <div class="modal-panel">
          <div class="modal-header">
            <h3>导入公众号文章</h3>
            <button class="modal-close-btn" @click="emit('close')">
              <AppIcon name="x" :size="14" />
            </button>
          </div>
          <div class="mode-tabs">
            <button :class="{ active: mode === 'url' }" @click="mode = 'url'">URL 爬取</button>
            <button :class="{ active: mode === 'content' }" @click="mode = 'content'">手动粘贴</button>
          </div>
          <div class="form-group">
            <label>标题</label>
            <input v-model="title" type="text" class="form-input" placeholder="输入标题（可选）" />
          </div>
          <div v-if="mode === 'url'" class="form-group">
            <label>公众号文章 URL</label>
            <input v-model="url" type="url" class="form-input" placeholder="https://mp.weixin.qq.com/s/..." />
          </div>
          <div v-else class="form-group">
            <label>文章内容</label>
            <textarea
              v-model="content"
              class="form-textarea"
              rows="10"
              placeholder="粘贴文章内容..."
            ></textarea>
          </div>
          <div class="actions">
            <button class="btn btn-secondary" @click="emit('close')">取消</button>
            <button
              class="btn btn-primary"
              :disabled="importing || (mode === 'url' ? !url : !content)"
              @click="handleImport"
            >
              {{ importing ? '导入中...' : '导入' }}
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
.modal-header h3 {
  margin: 0;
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

.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}

.mode-tabs {
  display: flex;
  gap: 0;
  margin-bottom: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.mode-tabs button {
  flex: 1;
  padding: 9px;
  border: none;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  background: var(--color-bg);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.mode-tabs button.active {
  background: var(--color-primary);
  color: #fff;
  font-weight: 500;
}
</style>
