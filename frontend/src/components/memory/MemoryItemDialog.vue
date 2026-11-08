<script setup>
/**
 * 新建 / 编辑一条自定义记忆。
 *
 * 表单只负责收集与校验，保存请求由 MemoryView 统一发出：这样新建与编辑共用
 * 同一套错误提示和列表刷新逻辑。
 */
import { computed, ref, watch } from 'vue'
import { MEMORY_KINDS, MEMORY_KIND_MAP } from '../../utils/memoryMeta'
import AppIcon from '../common/AppIcon.vue'
import ModalShell from '../common/ModalShell.vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  item: { type: Object, default: null },
  saving: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['close', 'save'])

const form = ref({ kind: 'fact', title: '', content: '', tagsText: '', pinned: false, active: true })

function reset() {
  const source = props.item
  form.value = {
    kind: source?.kind || 'fact',
    title: source?.title || '',
    content: source?.content || '',
    tagsText: (source?.tags || []).join('、'),
    pinned: Boolean(source?.pinned),
    active: source?.active !== false,
  }
}

watch(
  () => [props.show, props.item?.id],
  () => {
    if (props.show) reset()
  },
  { immediate: true },
)

const kindHint = computed(() => MEMORY_KIND_MAP[form.value.kind]?.hint || '')
const canSave = computed(() => form.value.title.trim().length > 0 && !props.saving)

function parseTags(text) {
  const seen = []
  for (const raw of String(text || '').split(/[,，、\n]/)) {
    const value = raw.trim()
    if (value && !seen.includes(value)) seen.push(value)
  }
  return seen.slice(0, 10)
}

function submit() {
  if (!canSave.value) return
  emit('save', {
    kind: form.value.kind,
    title: form.value.title.trim(),
    content: form.value.content.trim(),
    tags: parseTags(form.value.tagsText),
    pinned: form.value.pinned,
    active: form.value.active,
  })
}
</script>

<template>
  <ModalShell :show="show" :title="item ? '编辑记忆' : '新建记忆'" max-width="560px" @close="emit('close')">
    <div class="form-group">
      <label for="memory-kind">类型</label>
      <select id="memory-kind" v-model="form.kind" class="form-select">
        <option v-for="kind in MEMORY_KINDS" :key="kind.value" :value="kind.value">
          {{ kind.label }}
        </option>
      </select>
      <p class="memory-hint">{{ kindHint }}</p>
    </div>
    <div class="form-group">
      <label for="memory-title">标题</label>
      <input
        id="memory-title"
        v-model="form.title"
        class="form-input"
        maxlength="100"
        placeholder="例如：在做数字人文方向的毕业设计"
      />
    </div>
    <div class="form-group">
      <label for="memory-content">内容</label>
      <textarea
        id="memory-content"
        v-model="form.content"
        class="form-textarea"
        rows="5"
        maxlength="4000"
        placeholder="补充背景、范围或你希望助手记住的细节"
      ></textarea>
    </div>
    <div class="form-group">
      <label for="memory-tags">标签</label>
      <input
        id="memory-tags"
        v-model="form.tagsText"
        class="form-input"
        placeholder="用逗号分隔，最多 10 个"
      />
    </div>
    <div class="memory-checks">
      <label class="memory-check">
        <input v-model="form.pinned" type="checkbox" />
        <span>置顶（优先注入对话上下文）</span>
      </label>
      <label class="memory-check">
        <input v-model="form.active" type="checkbox" />
        <span>启用（停用后保留但不参与对话）</span>
      </label>
    </div>
    <p v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
    </p>
    <template #footer>
      <button class="btn btn-secondary" type="button" :disabled="saving" @click="emit('close')">取消</button>
      <button class="btn btn-primary" type="button" :disabled="!canSave" @click="submit">
        {{ saving ? '保存中…' : '保存' }}
      </button>
    </template>
  </ModalShell>
</template>

<style scoped>
.memory-hint {
  margin: var(--space-1) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.memory-checks {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2) 0 var(--space-3);
}

.memory-check {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}
</style>
