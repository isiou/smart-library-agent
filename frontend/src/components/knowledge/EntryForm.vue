<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  entry: { type: Object, default: null },
})

const emit = defineEmits(['close', 'save'])

const title = ref('')
const content = ref('')
const category = ref('general')
const saving = ref(false)

watch(
  () => props.show,
  (val) => {
    if (val && props.entry) {
      title.value = props.entry.title || ''
      content.value = props.entry.content || ''
      category.value = props.entry.category || 'general'
    } else if (val) {
      title.value = ''
      content.value = ''
      category.value = 'general'
    }
  },
)

function handleSave() {
  if (!title.value.trim() || !content.value.trim()) return
  emit('save', {
    title: title.value.trim(),
    content: content.value.trim(),
    category: category.value,
  })
}
</script>

<template>
  <div v-if="show" class="dialog-overlay" @click.self="emit('close')">
    <div class="form-dialog">
      <h3>{{ entry ? '编辑条目' : '新建条目' }}</h3>
      <div class="form-group">
        <label>标题</label>
        <input v-model="title" type="text" placeholder="输入标题" />
      </div>
      <div class="form-group">
        <label>分类</label>
        <select v-model="category">
          <option value="general">通用</option>
          <option value="faq">常见问答</option>
          <option value="announcement">公告</option>
          <option value="regulation">规章制度</option>
        </select>
      </div>
      <div class="form-group">
        <label>内容</label>
        <textarea v-model="content" rows="8" placeholder="输入知识库内容"></textarea>
      </div>
      <div class="form-actions">
        <button class="btn-cancel" @click="emit('close')">取消</button>
        <button class="btn-save" @click="handleSave" :disabled="!title.trim() || !content.trim()">
          保存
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
.form-dialog {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  width: 560px;
  max-width: 90vw;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
}
.form-dialog h3 {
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
.form-group input,
.form-group select,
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
.form-group select:focus,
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
.btn-save {
  padding: 8px 20px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 14px;
}
.btn-save:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
