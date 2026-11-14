<script setup>
import { ref, watch, computed, onBeforeUnmount } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import ModalShell from '../common/ModalShell.vue'
import ConfirmDialog from '../common/ConfirmDialog.vue'
import { KNOWLEDGE_CATEGORIES } from '../../utils/knowledgeMeta'

const props = defineProps({
  show: { type: Boolean, default: false },
  uploading: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['close', 'upload'])

const file = ref(null)
const category = ref(KNOWLEDGE_CATEGORIES[0])
const refine = ref(true)
// 整理用哪个模型由服务端 `REFINE_PROVIDER` 决定，此处只允许单次上传覆盖它。
// DeepSeek 密钥保存在后端环境变量（DEEPSEEK_API_KEY）里，从不下发到浏览器。
const refineProvider = ref(localStorage.getItem('refine_provider') || '')

// 整理是分钟级长任务：弹窗里只给「已处理秒数」，不编造百分比（后端无进度字段）。
const elapsed = ref(0)
let elapsedTimer = null
watch(
  () => props.uploading,
  (busy) => {
    if (busy) {
      elapsed.value = 0
      if (elapsedTimer) clearInterval(elapsedTimer)
      elapsedTimer = setInterval(() => {
        elapsed.value += 1
      }, 1000)
    } else if (elapsedTimer) {
      clearInterval(elapsedTimer)
      elapsedTimer = null
    }
  },
)
onBeforeUnmount(() => {
  if (elapsedTimer) clearInterval(elapsedTimer)
  elapsedTimer = null
})

/**
 * Esc / X 关闭的唯一入口：上传进行中不直接关，先确认。
 * 不确认就关的话，后端可能已在落盘建条目，用户却看不到任何结果，
 * 误以为失败而重传会造出重复条目。
 */
const showCloseConfirm = ref(false)
function requestClose() {
  if (props.uploading) {
    showCloseConfirm.value = true
    return
  }
  emit('close')
}
function confirmClose() {
  showCloseConfirm.value = false
  emit('close')
}

watch(
  () => props.show,
  (val) => {
    if (val) {
      file.value = null
      localError.value = ''
      showCloseConfirm.value = false
    }
  },
)

function saveProvider(val) {
  refineProvider.value = val
  if (val) localStorage.setItem('refine_provider', val)
  else localStorage.removeItem('refine_provider')
}

// 客户端先拦一道大小上限：等后端 400 再报，用户已经白传了一遍。
const MAX_PDF_MB = 50
const localError = ref('')

function validateFile() {
  if (file.value && file.value.size > MAX_PDF_MB * 1024 * 1024) {
    localError.value = `文件超过 ${MAX_PDF_MB} MB 上限，请拆分后再上传`
    file.value = null
  }
}

function handleFileChange(e) {
  localError.value = ''
  file.value = e.target.files[0] || null
  // 先清空 value：同一个文件连选两次也要能触发 change（与 ChatInput 同一条规则）。
  e.target.value = ''
  validateFile()
}

function removeFile() {
  file.value = null
  localError.value = ''
}

function handleUpload() {
  if (!file.value) return
  emit('upload', file.value, category.value, refine.value, refineProvider.value)
}

const fileSize = computed(() => {
  if (!file.value) return ''
  const kb = file.value.size / 1024
  return kb > 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${Math.round(kb)} KB`
})

function onDrop(e) {
  const f = e.dataTransfer.files[0]
  if (!f) return
  if (f.type === 'application/pdf' || f.name?.toLowerCase().endsWith('.pdf')) {
    localError.value = ''
    file.value = f
    validateFile()
    return
  }
  localError.value = '仅支持 PDF 文件'
}
</script>

<template>
  <ModalShell v-if="show" :show="true" title="上传 PDF 文档" max-width="560px" @close="requestClose">
    <div class="panel-top">
      <AppIcon name="upload-cloud" :size="28" class="panel-icon" />
      <p class="panel-desc">支持 PDF 格式，最大 {{ MAX_PDF_MB }} MB</p>
    </div>

    <!-- 拖拽上传区 -->
    <div class="drop-zone" :class="{ 'has-file': !!file }" @dragover.prevent @drop.prevent="onDrop">
      <input v-if="!file" type="file" accept=".pdf" aria-label="选择 PDF 文件" @change="handleFileChange" />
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
        <button
          class="btn btn-ghost file-card-remove"
          type="button"
          title="移除"
          aria-label="移除附件"
          @click.stop="removeFile"
        >
          <AppIcon name="x" :size="14" />
        </button>
      </div>
    </div>

    <!-- 分类与处理方式 -->
    <div class="options-row">
      <div class="option">
        <label for="pdf-category" class="option-label">分类</label>
        <select id="pdf-category" v-model="category" class="form-select">
          <option v-for="c in KNOWLEDGE_CATEGORIES" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div class="option">
        <label class="option-label">处理方式</label>
        <label class="toggle-row" :class="{ active: refine }">
          <input type="checkbox" v-model="refine" />
          <span class="toggle-track">
            <span class="toggle-thumb"></span>
          </span>
          <span class="toggle-text">自动整理</span>
        </label>
      </div>
    </div>

    <div v-if="refine" class="refine-config">
      <div class="provider-row">
        <label class="provider-option" :class="{ active: refineProvider === '' }">
          <input type="radio" value="" :checked="refineProvider === ''" @change="saveProvider('')" />
          <span>服务器默认</span>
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
        <label class="provider-option" :class="{ active: refineProvider === 'ollama' }">
          <input
            type="radio"
            value="ollama"
            :checked="refineProvider === 'ollama'"
            @change="saveProvider('ollama')"
          />
          <span>本地处理</span>
        </label>
      </div>
      <div class="refine-hint">
        <AppIcon name="bot" :size="14" />
        <span v-if="refineProvider === 'deepseek'"> 服务端自动整理，适合长文档；密钥由后端配置 </span>
        <span v-else-if="refineProvider === 'ollama'">
          本地处理，可修正 OCR 乱码、合并断行、还原段落结构；大文档可能超出上下文长度
        </span>
        <span v-else> 使用服务器默认整理方式，无需填写密钥 </span>
      </div>
    </div>

    <p v-if="localError || error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="16" />
        <span>{{ localError || error }}</span>
      </span>
    </p>

    <!-- 长任务只报已耗时（后端无进度字段，不编造百分比），并告知可以先走、
         结果稍后出现在列表 —— 否则用户面对无限「处理中…」只能干等或误判失败。 -->
    <p v-if="uploading" class="upload-elapsed">
      <AppIcon name="loader" :size="14" />
      已处理 {{ elapsed }} 秒。可以先关闭窗口，整理完成后条目会出现在列表中。
    </p>

    <template #footer>
      <button class="btn btn-secondary" :disabled="uploading" @click="requestClose">取消</button>
      <button class="btn btn-primary upload-btn" :disabled="!file || uploading" @click="handleUpload">
        <AppIcon v-if="uploading" name="loader" :size="16" />
        {{ uploading ? '处理中…' : '开始上传' }}
      </button>
    </template>

    <!-- 上传进行中按 Esc / 点 X：不直接关，先确认（BaseModal 支持叠层，确认框在上）。 -->
    <ConfirmDialog
      :show="showCloseConfirm"
      title="正在上传"
      message="文件仍在上传与整理中。现在关闭窗口吗？上传与整理会在后台继续，完成后条目会出现在列表中。"
      confirm-label="关闭窗口"
      @confirm="confirmClose"
      @cancel="showCloseConfirm = false"
    />
  </ModalShell>
</template>

<style scoped>
.panel-top {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}

.panel-icon {
  color: var(--color-primary-text);
  flex-shrink: 0;
  margin-top: 2px;
}

.panel-desc {
  font-size: var(--text-sm);
  color: var(--color-text-muted);
  margin: 0;
}

/* 拖拽区 */
.drop-zone {
  position: relative;
  border: 2px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-8) var(--space-6);
  text-align: center;
  cursor: pointer;
  /* has-file 态会改 padding，hover 改边框与底色 —— 三者都在过渡里。 */
  transition:
    background var(--duration-normal) ease,
    border-color var(--duration-normal) ease,
    padding var(--duration-normal) ease;
  background: var(--color-inset);
  margin-bottom: var(--space-4);
}

.drop-zone:hover {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
}

.drop-zone.has-file {
  border-style: solid;
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
  padding: var(--space-3) var(--space-4);
}

.drop-zone input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}

/* 覆盖整块拖拽区的 file input 不可见，键盘焦点必须由容器补上。 */
.drop-zone:focus-within {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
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
  color: var(--color-primary-text);
  font-weight: var(--weight-medium);
}

/* 已选文件卡片 */
.file-card {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.file-card-icon {
  color: var(--color-primary-text);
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
  font-weight: var(--weight-medium);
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

/* 选项行 */
.options-row {
  display: flex;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}

.option {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.option-label {
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

/* AI 整理开关 */
.toggle-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
  user-select: none;
}

/* 透明而不是 display:none：隐藏输入仍要能接收键盘焦点。 */
.toggle-row input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.toggle-row:focus-within .toggle-track {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.toggle-track {
  width: 36px;
  height: 20px;
  border-radius: var(--radius-lg);
  background: var(--color-border);
  position: relative;
  transition: background var(--duration-normal);
  flex-shrink: 0;
}

.toggle-row.active .toggle-track {
  background: var(--color-primary-strong);
}

.toggle-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--color-thumb);
  transition: transform var(--duration-normal);
}

.toggle-row.active .toggle-thumb {
  transform: translateX(16px);
}

.toggle-text {
  font-size: var(--text-sm);
  color: var(--color-text);
}

/* 整理方式提示 */
.refine-config {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  background: var(--color-inset);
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
  gap: var(--space-1);
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
  cursor: pointer;
  font-size: var(--text-sm);
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.provider-option.active {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.provider-option input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.provider-option:focus-within {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.refine-hint {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  background: var(--color-inset);
  border-radius: var(--radius-md);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-bottom: var(--space-4);
}

/* 操作按钮 */
.upload-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 120px;
  justify-content: center;
}

/* 长任务已耗时提示：与全局 notice-banner 同一套视觉语言，但不占错误位 */
.upload-elapsed {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
}

@media (max-width: 560px) {
  .options-row {
    flex-direction: column;
  }
}
</style>
