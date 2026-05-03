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

async function handleSave() {
  if (!title.value.trim() || !content.value.trim()) return
  saving.value = true
  try {
    emit('save', {
      title: title.value.trim(),
      content: content.value.trim(),
      category: category.value,
    })
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <teleport to="body">
    <div v-if="show" class="modal-overlay" @click.self="emit('close')">
      <div class="modal-panel">
        <h3>{{ entry ? '编辑条目' : '新建条目' }}</h3>
        <div class="form-group">
          <label>标题</label>
          <input v-model="title" type="text" class="form-input" placeholder="输入标题" />
        </div>
        <div class="form-group">
          <label>分类</label>
          <select v-model="category" class="form-select">
            <option value="general">通用</option>
            <option value="faq">常见问答</option>
            <option value="announcement">公告</option>
            <option value="regulation">规章制度</option>
          </select>
        </div>
        <div class="form-group">
          <label>内容</label>
          <textarea v-model="content" class="form-textarea" rows="8" placeholder="输入知识库内容"></textarea>
        </div>
        <div class="actions">
          <button class="btn btn-secondary" @click="emit('close')">取消</button>
          <button
            class="btn btn-primary"
            @click="handleSave"
            :disabled="!title.trim() || !content.trim() || saving"
          >
            {{ saving ? '保存中...' : '保存' }}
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
</style>
