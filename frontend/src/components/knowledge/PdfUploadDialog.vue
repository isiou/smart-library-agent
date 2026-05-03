<script setup>
import { ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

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
    emit('upload', file.value, category.value)
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <teleport to="body">
    <div v-if="show" class="modal-overlay" @click.self="emit('close')">
      <div class="modal-panel">
        <h3>上传 PDF 文档</h3>
        <div class="form-group">
          <label>分类</label>
          <select v-model="category" class="form-select">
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
            <div v-if="!file" class="file-placeholder">
              <AppIcon name="file-text" :size="32" />
              <p>拖拽 PDF 文件到此处或点击选择</p>
            </div>
            <p v-else class="file-name">{{ file.name }}</p>
          </div>
        </div>
        <div class="actions">
          <button class="btn btn-secondary" @click="emit('close')">取消</button>
          <button class="btn btn-primary" @click="handleUpload" :disabled="!file || uploading">
            {{ uploading ? '上传中...' : '上传并处理' }}
          </button>
        </div>
      </div>
    </div>
  </teleport>
</template>

<style scoped>
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  margin-top: var(--space-5);
}

.file-drop {
  border: 2px dashed var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-8);
  text-align: center;
  cursor: pointer;
  transition:
    border-color var(--transition-fast),
    background var(--transition-fast);
}

.file-drop:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.file-drop input {
  width: 100%;
  cursor: pointer;
  font-size: var(--text-sm);
}

.file-placeholder {
  color: var(--color-text-muted);
}

.file-placeholder p {
  margin-top: var(--space-2);
  font-size: var(--text-sm);
}

.file-name {
  color: var(--color-primary);
  font-weight: 500;
  font-size: var(--text-base);
}
</style>
