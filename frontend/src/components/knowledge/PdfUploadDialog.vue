<script setup>
import { ref, watch, computed } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  uploading: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'upload'])

const file = ref(null)
const category = ref('general')
const refine = ref(true)
// NOTE: API key stored in sessionStorage — cleared when browser closes.
// For production, consider a backend proxy instead of client-side API key storage.
const refineProvider = ref(localStorage.getItem('refine_provider') || 'ollama')
const deepseekApiKey = ref(sessionStorage.getItem('deepseek_api_key') || '')

watch(
  () => props.show,
  (val) => {
    if (val) file.value = null
  },
)

function saveProvider(val) {
  refineProvider.value = val
  localStorage.setItem('refine_provider', val)
}

function saveApiKey(val) {
  deepseekApiKey.value = val
  sessionStorage.setItem('deepseek_api_key', val)
}

function handleFileChange(e) {
  file.value = e.target.files[0]
}

function handleUpload() {
  if (!file.value) return
  emit('upload', file.value, category.value, refine.value, refineProvider.value, deepseekApiKey.value)
}

const fileSize = computed(() => {
  if (!file.value) return ''
  const kb = file.value.size / 1024
  return kb > 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${Math.round(kb)} KB`
})

function onDrop(e) {
  const f = e.dataTransfer.files[0]
  if (f?.type === 'application/pdf' || f?.name?.toLowerCase().endsWith('.pdf')) {
    file.value = f
  }
}
</script>

<template>
  <teleport to="body">
    <Transition name="modal">
      <div v-if="show" class="modal-overlay" @click.self="!uploading && emit('close')">
        <div class="modal-panel upload-panel">
          <div class="panel-top">
            <AppIcon name="upload-cloud" :size="28" class="panel-icon" />
            <div>
              <h2>上传 PDF 文档</h2>
              <p class="panel-desc">支持 PDF 格式，最大 {{ 50 }} MB</p>
            </div>
            <button class="panel-close" @click="emit('close')">
              <AppIcon name="x" :size="14" />
            </button>
          </div>

          <!-- Drop zone -->
          <div class="drop-zone" :class="{ 'has-file': !!file }" @dragover.prevent @drop.prevent="onDrop">
            <input type="file" accept=".pdf" @change="handleFileChange" />
            <template v-if="!file">
              <AppIcon name="file-text" :size="40" class="drop-icon" />
              <p class="drop-text">拖拽 PDF 到此处，或<span class="drop-link">点击选择文件</span></p>
            </template>
            <div v-else class="file-card">
              <AppIcon name="file-text" :size="24" class="file-card-icon" />
              <div class="file-card-info">
                <span class="file-card-name">{{ file.name }}</span>
                <span class="file-card-size">{{ fileSize }}</span>
              </div>
              <button class="btn btn-ghost file-card-remove" title="移除" @click.stop="file = null">
                <AppIcon name="x" :size="14" />
              </button>
            </div>
          </div>

          <!-- Options -->
          <div class="options-row">
            <div class="option">
              <label class="option-label">分类</label>
              <select v-model="category" class="form-select">
                <option value="general">通用</option>
                <option value="faq">常见问答</option>
                <option value="regulation">规章制度</option>
              </select>
            </div>
            <div class="option">
              <label class="option-label">处理方式</label>
              <label class="toggle-row" :class="{ active: refine }">
                <input v-model="refine" type="checkbox" />
                <span class="toggle-track">
                  <span class="toggle-thumb"></span>
                </span>
                <span class="toggle-text">AI 智能整理</span>
              </label>
            </div>
          </div>

          <div v-if="refine" class="refine-config">
            <div class="provider-row">
              <label class="provider-option" :class="{ active: refineProvider === 'ollama' }">
                <input
                  type="radio"
                  value="ollama"
                  :checked="refineProvider === 'ollama'"
                  @change="saveProvider('ollama')"
                />
                <span>Ollama 本地</span>
              </label>
              <label class="provider-option" :class="{ active: refineProvider === 'deepseek' }">
                <input
                  type="radio"
                  value="deepseek"
                  :checked="refineProvider === 'deepseek'"
                  @change="saveProvider('deepseek')"
                />
                <span>DeepSeek API</span>
              </label>
            </div>
            <div v-if="refineProvider === 'deepseek'" class="apikey-row">
              <input
                :value="deepseekApiKey"
                type="password"
                class="form-input"
                placeholder="输入 DeepSeek API Key"
                @input="saveApiKey($event.target.value)"
              />
            </div>
            <div class="refine-hint">
              <AppIcon name="bot" :size="14" />
              <span v-if="refineProvider === 'deepseek'">DeepSeek 云端模型处理，效果更佳（需 API Key）</span>
              <span v-else>本地 LLM 自动修正 OCR 乱码、合并断行、还原段落结构</span>
            </div>
          </div>

          <!-- Actions -->
          <div class="actions-row">
            <button class="btn btn-secondary" :disabled="uploading" @click="emit('close')">取消</button>
            <button class="btn btn-primary upload-btn" :disabled="!file || uploading" @click="handleUpload">
              <AppIcon v-if="uploading" name="loader" :size="16" />
              {{ uploading ? '处理中...' : '开始上传' }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </teleport>
</template>

<style scoped>
.upload-panel {
  max-width: 520px;
}

.panel-top {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}

.panel-close {
  margin-left: auto;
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
  flex-shrink: 0;
  transition: all 0.15s;
}
.panel-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.panel-icon {
  color: var(--color-primary);
  flex-shrink: 0;
  margin-top: 2px;
}

.panel-top h2 {
  font-size: var(--text-lg);
  font-weight: 600;
  margin: 0 0 2px;
}

.panel-desc {
  font-size: var(--text-sm);
  color: var(--color-text-muted);
  margin: 0;
}

/* Drop zone */
.drop-zone {
  position: relative;
  border: 2px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-8) var(--space-6);
  text-align: center;
  cursor: pointer;
  transition: all 0.2s ease;
  background: var(--color-bg);
  margin-bottom: var(--space-4);
}

.drop-zone:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.drop-zone.has-file {
  border-style: solid;
  border-color: var(--color-primary);
  background: var(--color-primary-light);
  padding: var(--space-3) var(--space-4);
}

.drop-zone input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}

.drop-icon {
  color: var(--color-text-muted);
  margin-bottom: var(--space-3);
}

.drop-text {
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.drop-link {
  color: var(--color-primary);
  font-weight: 500;
}

/* File card */
.file-card {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.file-card-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.file-card-info {
  flex: 1;
  text-align: left;
  min-width: 0;
}

.file-card-name {
  display: block;
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-card-size {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.file-card-remove {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.file-card-remove:hover {
  color: var(--color-error);
}

/* Options row */
.options-row {
  display: flex;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}

.option {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.option-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

/* AI toggle */
.toggle-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
  user-select: none;
}

.toggle-row input {
  display: none;
}

.toggle-track {
  width: 36px;
  height: 20px;
  border-radius: 10px;
  background: var(--color-border);
  position: relative;
  transition: background 0.2s;
  flex-shrink: 0;
}

.toggle-row.active .toggle-track {
  background: var(--color-primary);
}

.toggle-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  transition: transform 0.2s;
}

.toggle-row.active .toggle-thumb {
  transform: translateX(16px);
}

.toggle-text {
  font-size: var(--text-sm);
  color: var(--color-text);
}

/* Refine hint */
.refine-config {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  background: var(--color-bg);
  margin-bottom: var(--space-4);
}

.provider-row {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.provider-option {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
  cursor: pointer;
  font-size: var(--text-sm);
  transition: all var(--transition-fast);
}

.provider-option.active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
  color: var(--color-primary);
}

.provider-option input {
  display: none;
}

.apikey-row {
  margin-bottom: var(--space-2);
}

.apikey-row input {
  font-size: var(--text-sm);
  font-family: var(--font-mono);
}

.refine-hint {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  background: var(--color-bg);
  border-radius: var(--radius-md);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-bottom: var(--space-4);
}

/* Actions */
.actions-row {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}

.upload-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 120px;
  justify-content: center;
}

@media (max-width: 540px) {
  .options-row {
    flex-direction: column;
  }
}
</style>
