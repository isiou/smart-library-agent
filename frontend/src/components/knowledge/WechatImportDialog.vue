<script setup>
import { ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import ModalShell from '../common/ModalShell.vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  importing: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['close', 'import'])

const mode = ref('url')
const url = ref('')
const title = ref('')
const content = ref('')

// 每次打开都回到空白表单：上一次导入留下的 URL / 正文对下一次没有意义， 反而会在误点「导入」时把旧文章再导一遍
watch(
  () => props.show,
  (val) => {
    if (val) {
      mode.value = 'url'
      url.value = ''
      title.value = ''
      content.value = ''
    }
  },
)

/** 处理Import信息 */
function handleImport() {
  if (mode.value === 'url') {
    emit('import', { url: url.value, title: title.value || undefined })
  } else {
    emit('import', { title: title.value, content: content.value })
  }
}
</script>

<template>
  <ModalShell v-if="show" :show="true" title="导入公众号文章" max-width="560px" @close="emit('close')">
    <div class="mode-tabs" role="group" aria-label="导入方式">
      <button
        type="button"
        :class="{ active: mode === 'url' }"
        :aria-pressed="mode === 'url'"
        @click="mode = 'url'"
      >
        链接导入
      </button>
      <button
        type="button"
        :class="{ active: mode === 'content' }"
        :aria-pressed="mode === 'content'"
        @click="mode = 'content'"
      >
        手动粘贴
      </button>
    </div>
    <div class="form-group">
      <label for="wechat-import-title">标题</label>
      <input
        id="wechat-import-title"
        v-model="title"
        type="text"
        class="form-input"
        placeholder="输入标题（可选）"
      />
    </div>
    <div v-if="mode === 'url'" class="form-group">
      <label for="wechat-import-url">公众号文章 URL</label>
      <input
        id="wechat-import-url"
        v-model="url"
        type="url"
        class="form-input"
        placeholder="https://mp.weixin.qq.com/s/..."
      />
    </div>
    <div v-else class="form-group">
      <label for="wechat-import-content">文章内容</label>
      <textarea
        id="wechat-import-content"
        v-model="content"
        class="form-textarea"
        rows="10"
        placeholder="粘贴文章内容"
      ></textarea>
    </div>
    <p v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="16" />
        <span>{{ error }}</span>
      </span>
    </p>
    <template #footer>
      <button class="btn btn-secondary" :disabled="props.importing" @click="emit('close')">取消</button>
      <button
        class="btn btn-primary"
        :disabled="props.importing || (mode === 'url' ? !url : !content)"
        @click="handleImport"
      >
        {{ props.importing ? '导入中…' : '导入' }}
      </button>
    </template>
  </ModalShell>
</template>

<style scoped>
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
  background: var(--color-inset);
  cursor: pointer;
  /** active 态改底色、文字色与字重，font-weight 在现代浏览器可插值，一并保留 */
  transition:
    background var(--transition-fast),
    color var(--transition-fast),
    font-weight var(--transition-fast);
}

.mode-tabs button.active {
  background: var(--color-primary-strong);
  color: var(--color-on-primary);
  font-weight: var(--weight-medium);
}
</style>
