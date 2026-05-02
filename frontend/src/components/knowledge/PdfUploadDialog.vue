<script setup>
import { ref } from 'vue'

defineProps({ show: { type: Boolean, default: false } })
const emit = defineEmits(['close', 'upload'])

const file = ref(null)
const category = ref('general')
const uploading = ref(false)

function handleFileChange(e) {
  file.value = e.target.files[0]
}

async function handleUpload() {
  if (!file.value) return
  uploading.value = true
  try {
    await emit('upload', file.value, category.value)
    file.value = null
    emit('close')
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <div v-if="show" class="dialog-overlay" @click.self="emit('close')">
    <div class="upload-dialog">
      <h3>上传 PDF 文档</h3>
      <div class="form-group">
        <label>分类</label>
        <select v-model="category">
          <option value="general">通用</option>
          <option value="faq">常见问答</option>
          <option value="regulation">规章制度</option>
        </select>
      </div>
      <div class="form-group">
        <label>选择文件</label>
        <div
          class="file-drop"
          @dragover.prevent
          @drop.prevent="
            (e) => {
              file = e.dataTransfer.files[0]
            }
          "
        >
          <input type="file" accept=".pdf" @change="handleFileChange" />
          <p v-if="!file">拖拽 PDF 文件到此处或点击选择</p>
          <p v-else class="file-name">{{ file.name }}</p>
        </div>
      </div>
      <div class="form-actions">
        <button class="btn-cancel" @click="emit('close')">取消</button>
        <button class="btn-upload" @click="handleUpload" :disabled="!file || uploading">
          {{ uploading ? '上传中...' : '上传并处理' }}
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
.upload-dialog {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  width: 480px;
  max-width: 90vw;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
}
.upload-dialog h3 {
  font-size: 16px;
  margin-bottom: 16px;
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
.form-group select {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 14px;
  background: var(--bg);
  color: var(--text);
}
.file-drop {
  border: 2px dashed var(--border);
  border-radius: var(--radius);
  padding: 24px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s;
}
.file-drop:hover {
  border-color: var(--primary);
}
.file-drop input {
  width: 100%;
  cursor: pointer;
}
.file-drop p {
  color: var(--text-light);
  font-size: 13px;
  margin-top: 8px;
}
.file-name {
  color: var(--primary) !important;
  font-weight: 500;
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
.btn-upload {
  padding: 8px 20px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 14px;
}
.btn-upload:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
