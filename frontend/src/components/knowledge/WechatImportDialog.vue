<script setup>
import { ref } from 'vue'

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
      await emit('import', { url: url.value, title: title.value || undefined })
    } else {
      await emit('import', { title: title.value, content: content.value })
    }
    url.value = ''
    title.value = ''
    content.value = ''
    emit('close')
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div v-if="show" class="dialog-overlay" @click.self="emit('close')">
    <div class="import-dialog">
      <h3>导入公众号文章</h3>
      <div class="mode-tabs">
        <button :class="{ active: mode === 'url' }" @click="mode = 'url'">URL 爬取</button>
        <button :class="{ active: mode === 'content' }" @click="mode = 'content'">手动粘贴</button>
      </div>
      <div class="form-group">
        <label>标题</label>
        <input v-model="title" type="text" placeholder="输入标题（可选）" />
      </div>
      <div v-if="mode === 'url'" class="form-group">
        <label>公众号文章 URL</label>
        <input v-model="url" type="url" placeholder="https://mp.weixin.qq.com/s/..." />
      </div>
      <div v-else class="form-group">
        <label>文章内容</label>
        <textarea v-model="content" rows="10" placeholder="粘贴文章内容..."></textarea>
      </div>
      <div class="form-actions">
        <button class="btn-cancel" @click="emit('close')">取消</button>
        <button
          class="btn-import"
          @click="handleImport"
          :disabled="importing || (mode === 'url' ? !url : !content)"
        >
          {{ importing ? '导入中...' : '导入' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dialog-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.import-dialog {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  width: 560px;
  max-width: 90vw;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
}
.import-dialog h3 {
  font-size: 16px;
  margin-bottom: 16px;
}
.mode-tabs {
  display: flex;
  gap: 0;
  margin-bottom: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}
.mode-tabs button {
  flex: 1;
  padding: 8px;
  border: none;
  background: var(--bg);
  font-size: 13px;
  color: var(--text-secondary);
}
.mode-tabs button.active {
  background: var(--primary);
  color: #fff;
}
.form-group {
  margin-bottom: 14px;
}
.form-group label {
  display: block;
  font-size: 13px;
  font-weight: 500;
  margin-bottom: 4px;
  color: var(--text-secondary);
}
.form-group input,
.form-group textarea {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 14px;
  background: var(--bg);
  color: var(--text);
  outline: none;
}
.form-group input:focus,
.form-group textarea:focus {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 16px;
}
.btn-cancel {
  padding: 8px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg);
  color: var(--text);
  font-size: 14px;
}
.btn-import {
  padding: 8px 20px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 14px;
}
.btn-import:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
