<script setup>
/**
 * 消息输入框。
 *
 * 圆角大容器：上面是 textarea，下面左边是提问时的开关
 * （深度思考 / 联网搜索），右边是附件、语音与发送图标。
 *
 * 偏好设置不放这里。 「个性化 / 上下文」是设置项而不是提问选项，
 * 放输入框里会和「深度思考」这类每次都要权衡的开关混在一起，两者语义不同。
 * 它们收在页头的「设置」里。
 */
import { computed, ref, watch, nextTick } from 'vue'
import { storeToRefs } from 'pinia'
import AppIcon from '../common/AppIcon.vue'
import { useChatStore } from '../../stores/chat'
import { useSpeech } from '../../composables/useSpeech'
import { notify } from '../../composables/useNotice'
import { isImeEnter } from '../../utils/keyboard'
import { attachmentIconName, attachmentMetaLabel } from '../../utils/attachmentMeta'

const props = defineProps({
  disabled: { type: Boolean, default: false },
  /** 当前会话是否就是正在生成的那一条；false 时只禁用发送，不显示停止键。 */
  streamingHere: { type: Boolean, default: true },
})

const emit = defineEmits(['send'])

const store = useChatStore()
const {
  currentSessionId,
  deepThink,
  webSearch,
  capabilities,
  pendingAttachments,
  attachmentUploading,
  attachmentBusy,
  attachmentError,
  isStreaming,
  streamingSessionId,
  sendLock,
} = storeToRefs(store)

const input = ref('')
const textareaRef = ref(null)
const fileRef = ref(null)

/** 历史加载期间整块输入区不可用；流式期间只锁发送，草稿仍可编辑。 */
const inputBlocked = computed(() => props.disabled)
const sendBlocked = computed(
  () => props.disabled || isStreaming.value || sendLock.value || attachmentBusy.value,
)

// 流式中的发送键不可用，title 要说清是谁在生成：本会话与另一会话的口径不同，
// 后者与 ChatView 的 other-stream-banner（「另一会话正在生成回答…」）保持一致。
const sendTitle = computed(() => {
  if (attachmentBusy.value) return '附件读取中'
  if (isStreaming.value) {
    return streamingSessionId.value && streamingSessionId.value !== currentSessionId.value
      ? '另一会话正在生成回答，完成后可在此发送'
      : '当前正在生成回答，请稍候'
  }
  if (inputBlocked.value) return '历史加载中，请稍候'
  return '发送'
})

const attachmentLimit = computed(() => capabilities.value.max_attachments || 4)
const attachmentAtLimit = computed(
  () => pendingAttachments.value.length + attachmentUploading.value >= attachmentLimit.value,
)
const fileAccept = computed(() => {
  const base = '.pdf,.docx,.txt,.md,.csv,.json,.log,.yaml,.yml'
  // 只有后端确认模型能读图时才把图片放进选择器；否则选了也只会收到 422。
  return capabilities.value.image_input ? `${base},.jpg,.jpeg,.png,.gif,.webp` : base
})

// 语音输入：引擎由 /speech/capabilities 决定 —— deepseek 时整段录音上传转写，
// browser 时用浏览器原生 Web Speech API（零密钥、音频不出本机）。
// 按能力检测隐藏入口 —— 不支持的浏览器（部分 Safari/Firefox）根本不显示麦克风按钮。
const { asrSupported, listening, transcribing, error: asrError, startListening, stopListening } = useSpeech()

// 浏览器路径是流式的：开始前记住已输入的文字，之后每一帧识别文本都替换语音片段，
// 不会把上一段 interim 结果重复追加。DeepSeek 路径只在录音结束后回填一次整段文本。
// 版本号按引擎收口：deepseek 的转写在停止后才交付，停止时不递增；
// 浏览器停止即收口，照旧递增。
let voiceBase = ''
let voiceSession = 0

/** 麦克风按钮的状态文案：转写中优先，其次录音中。 */
const voiceLabel = computed(() => {
  if (transcribing.value) return '转写中'
  return listening.value ? '停止语音输入' : '语音输入'
})
const voiceTitle = computed(() => {
  if (transcribing.value) return '正在把录音转成文字，请稍候'
  return listening.value ? '点击停止语音输入' : '用麦克风口述问题'
})

function toggleVoice() {
  if (listening.value) {
    const pending = stopListening()
    if (!pending) voiceSession += 1
    return
  }
  voiceBase = input.value.trim()
  const session = ++voiceSession
  const started = startListening((text) => {
    if (session !== voiceSession) return
    input.value = voiceBase ? `${voiceBase} ${text}` : text
    nextTick(autoResize)
  })
  if (!started) voiceBase = ''
}

const MAX_HEIGHT = 150

function autoResize() {
  const el = textareaRef.value
  if (!el) return
  el.style.height = 'auto'
  const newH = Math.min(el.scrollHeight, MAX_HEIGHT)
  el.style.height = newH + 'px'
  // 内容超出上限才出滚动条；出滚动条时补右侧内边距，避免文字被滚动条压住
  const overflowing = el.scrollHeight > MAX_HEIGHT
  el.style.overflowY = overflowing ? 'auto' : 'hidden'
  el.style.paddingRight = overflowing ? '12px' : ''
}

watch(input, () => nextTick(autoResize))

// maxlength=8000 由浏览器静默执行：粘贴超长文本会被无声截断。
// 粘贴前用剪贴板内容精确判断是否会截断；键入类插入在已到上限时也一律视为被丢弃。
// 提示走全局 useNotice，同一轮触发只在 1 秒内提示一次，避免连续粘贴刷屏。
const MAX_INPUT_LENGTH = 8000
let truncateNoticeAt = 0

function noticeTruncated() {
  const now = Date.now()
  if (now - truncateNoticeAt < 1000) return
  truncateNoticeAt = now
  notify('输入最长 8000 字，超出部分已截断', 'warning')
}

function onPaste(event) {
  const text = event.clipboardData?.getData('text') ?? ''
  if (!text) return
  const el = textareaRef.value
  const selected = el ? el.selectionEnd - el.selectionStart : 0
  const incoming = text.replace(/\r\n/g, '\n').length
  if (input.value.length - selected + incoming > MAX_INPUT_LENGTH) noticeTruncated()
}

function onBeforeInput(event) {
  if (!event.inputType?.startsWith('insert')) return
  if (input.value.length >= MAX_INPUT_LENGTH && event.data) noticeTruncated()
}

function handleSend() {
  const text = input.value.trim()
  if (!text || sendBlocked.value) return
  // 发送时立即收口语音：浏览器识别器在 stop 之后仍可能补一帧 final，
  // deepseek 的整段转写也可能在此时回来；两个窗口都要停止并递增版本号。
  if (listening.value || transcribing.value) {
    voiceSession += 1
    stopListening()
  }
  emit('send', text)
}

/** 只在消息真正入列后清空；会话创建失败时保留草稿。 */
function clear() {
  input.value = ''
  nextTick(autoResize)
}

defineExpose({ clear })

function onKeydown(e) {
  // 输入法组合期间的 Enter 是「确认候选」而不是「发送」。
  if (e.key === 'Enter' && !e.shiftKey && !isImeEnter(e)) {
    e.preventDefault()
    handleSend()
  }
}

/** 选文件后立刻上传 —— 文本抽取与图片校验都在服务端做。 */
async function onFileChange(event) {
  const files = Array.from(event.target.files || [])
  // 先清空 value：同一个文件连选两次也要能触发 change
  event.target.value = ''
  if (!files.length) return
  await store.attachFiles(files)
}
</script>

<template>
  <div class="composer-wrap">
    <div class="composer" :class="{ busy: inputBlocked }">
      <!-- 已选附件：每个文件一张小卡，显示本地预览、文件名与字数/体积 -->
      <div v-if="pendingAttachments.length || attachmentUploading || attachmentError" class="attach-row">
        <span v-for="item in pendingAttachments" :key="item.id" class="attach-chip">
          <img v-if="item.previewUrl" class="attach-thumb" :src="item.previewUrl" alt="" />
          <AppIcon v-else :name="attachmentIconName(item)" :size="14" />
          <span class="attach-name">{{ item.name }}</span>
          <span class="attach-meta">{{ attachmentMetaLabel(item) }}</span>
          <button
            class="attach-del"
            type="button"
            title="移除附件"
            aria-label="移除附件"
            @click="store.clearAttachment(item.id)"
          >
            <AppIcon name="x" :size="13" />
          </button>
        </span>
        <span v-if="attachmentUploading" class="attach-chip pending">
          <AppIcon name="loader" :size="14" />
          正在上传 {{ attachmentUploading }} 个附件…
        </span>
        <span v-if="attachmentError" class="attach-chip error" role="alert">
          <AppIcon name="info" :size="14" />
          {{ attachmentError }}
          <button
            class="attach-del"
            type="button"
            title="清除提示"
            aria-label="清除附件错误提示"
            @click="store.clearAttachmentError()"
          >
            <AppIcon name="x" :size="13" />
          </button>
        </span>
      </div>

      <textarea
        ref="textareaRef"
        v-model="input"
        class="input-area"
        rows="1"
        maxlength="8000"
        placeholder="输入问题或检索需求"
        aria-label="输入问题或检索需求"
        :disabled="inputBlocked"
        @paste="onPaste"
        @beforeinput="onBeforeInput"
        @keydown="onKeydown"
      />

      <div class="composer-foot">
        <div class="pills">
          <button
            v-if="capabilities.thinking_enabled"
            class="pill"
            type="button"
            :class="{ on: deepThink }"
            :aria-pressed="deepThink"
            title="先分析再作答，工具调用较多时耗时更长"
            @click="deepThink = !deepThink"
          >
            <AppIcon name="target" :size="14" />
            深度思考
          </button>
          <button
            class="pill"
            type="button"
            :class="{ on: webSearch }"
            :aria-pressed="webSearch"
            title="允许联网搜索补充馆藏与规章之外的信息"
            @click="webSearch = !webSearch"
          >
            <AppIcon name="search" :size="14" />
            联网搜索
          </button>
        </div>

        <div class="composer-actions">
          <button
            class="tool-btn"
            type="button"
            aria-label="上传附件"
            :disabled="attachmentBusy || sendBlocked || attachmentAtLimit"
            :title="
              attachmentAtLimit
                ? `一条消息最多带 ${attachmentLimit} 个附件`
                : capabilities.image_input
                  ? '上传图片、PDF、Word 或文本文件'
                  : '上传 PDF、Word 或文本文件'
            "
            @click="fileRef.click()"
          >
            <AppIcon name="upload-cloud" :size="17" />
          </button>
          <button
            v-if="asrSupported"
            class="tool-btn"
            type="button"
            :class="{ on: listening || transcribing }"
            :aria-pressed="listening"
            :disabled="sendBlocked || transcribing"
            :aria-label="voiceLabel"
            :title="voiceTitle"
            @click="toggleVoice"
          >
            <AppIcon :name="listening || transcribing ? 'loader' : 'mic'" :size="17" />
          </button>
          <input
            ref="fileRef"
            class="file-input"
            type="file"
            multiple
            :accept="fileAccept"
            @change="onFileChange"
          />

          <button
            v-if="isStreaming && streamingHere"
            class="send-btn stop-btn"
            type="button"
            title="停止生成"
            aria-label="停止生成"
            @click="store.stopStreaming()"
          >
            <AppIcon name="stop" :size="18" />
          </button>
          <button
            v-else
            class="send-btn"
            type="button"
            aria-label="发送"
            :disabled="sendBlocked || !input.trim()"
            :title="sendTitle"
            @click="handleSend"
          >
            <AppIcon name="send" :size="18" />
          </button>
        </div>
      </div>
    </div>
    <!-- 语音错误单独成行：输入提示在窄屏会隐藏，而手机正是语音输入的主要场景。 -->
    <p v-if="asrError" class="voice-error" role="alert">{{ asrError }}</p>
  </div>
</template>

<style scoped>
.composer-wrap {
  flex-shrink: 0;
  /* 左右内边距跟随会话列宽：输入框与上方的消息列共用 --chat-column 对齐。
     页头是例外（贴边），不跟这条列宽对齐。`max()` 保证窄屏时仍保留基础内边距。 */
  padding: var(--space-2) max(var(--space-4), calc((100% - var(--chat-column)) / 2)) var(--space-3);
}

/* 对话输入框在白色工作区里靠浅描边 + 柔影识别；深一档的 `--color-border-input`
   留给知识库搜索这类小表单控件，避免一条深灰线把整块对话打散。 */
.composer {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 12px 12px 10px 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  box-shadow: var(--shadow-composer);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.composer:focus-within {
  border-color: var(--color-primary);
}

.composer.busy {
  opacity: 0.75;
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.pills {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

/* 附件 / 语音 / 发送收在右侧：提问开关留在左侧，输入区一眼能分清
   「这次怎么问」与「把话发出去」。 */
.composer-actions {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-shrink: 0;
  margin-left: auto;
}

.tool-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.tool-btn:hover:not(:disabled) {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.tool-btn.on {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.tool-btn.on :deep(svg) {
  animation: spin var(--duration-spin) linear infinite;
}

.tool-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* 附件：本地文件选择框只作为触发点，界面用上面的胶囊呈现 */
.file-input {
  display: none;
}

.attach-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 2px 2px;
}

.attach-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 4px 8px;
  overflow-wrap: anywhere;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.attach-chip.error {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.attach-chip.pending :deep(svg) {
  animation: spin var(--duration-spin) linear infinite;
}

.attach-thumb {
  width: 18px;
  height: 18px;
  border-radius: var(--radius-sm);
  object-fit: cover;
  flex-shrink: 0;
}

.attach-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 220px;
}

.attach-meta {
  color: var(--color-text-muted);
  flex-shrink: 0;
}

.attach-del {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  flex-shrink: 0;
}

/* 视觉保持 18px，命中区扩到 34px（与书目卡片的删除按钮同一做法）；
   祖先链上没有 overflow:hidden，不会被裁剪。 */
.attach-del::before {
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: var(--radius-sm);
}

.attach-del:hover {
  background: var(--color-error-bg);
  /* 与 .feedback-btn-no.active 同款：错误底色上的前景用 --color-error-text，
     亮色下 --color-error 只有 4.4:1，达不到 4.5:1。 */
  color: var(--color-error-text);
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 11px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.pill:hover:not(:disabled) {
  background: var(--color-inset);
}

.pill.on {
  border-color: color-mix(in srgb, var(--color-primary) 18%, transparent);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.pill:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.voice-error {
  margin: 6px 0 0;
  text-align: center;
  font-size: var(--text-xs);
  color: var(--color-error-text);
}

.input-area {
  width: 100%;
  padding: 4px 4px 0;
  border: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--text-base);
  font-family: inherit;
  line-height: var(--leading-normal);
  resize: none;
  overflow-y: hidden;
  min-height: 26px;
  max-height: 150px;
  scrollbar-width: thin;
  scrollbar-color: var(--color-border) transparent;
}

.input-area:focus {
  outline: none;
}

.input-area:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.send-btn {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-full);
  border: none;
  background: var(--color-primary-strong);
  color: var(--color-on-primary);
  cursor: pointer;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.send-btn:hover:not(:disabled) {
  transform: scale(1.06);
}

.send-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  transform: none;
}

/* 流式进行中把发送键换成停止键：颜色区别于主色，避免连点两下变成「又发了一条」。 */
.stop-btn {
  background: var(--color-error);
}

.stop-btn:hover {
  transform: scale(1.05);
}

@media (max-width: 767px) {
  .composer-wrap {
    padding: var(--space-2) var(--space-3) var(--space-3);
  }
}
</style>
