<script setup>
/**
 * 消息输入框。
 *
 * 圆角大容器：上面是 textarea，下面一行左边是提问时的开关
 * （深度思考 / 联网搜索 / 附件），右边是发送按钮。
 *
 * 偏好设置不放这里。 「个性化 / 上下文」是设置项而不是提问选项，
 * 放输入框里会和「深度思考」这类每次都要权衡的开关混在一起，两者语义不同。
 * 它们收在页头的「设置」里。
 */
import { ref, watch, nextTick } from 'vue'
import { storeToRefs } from 'pinia'
import AppIcon from '../common/AppIcon.vue'
import { useChatStore } from '../../stores/chat'
import { useSpeech } from '../../composables/useSpeech'

const props = defineProps({
  disabled: { type: Boolean, default: false },
  /** 当前会话是否就是正在生成的那一条；false 时只禁用发送，不显示停止键。 */
  streamingHere: { type: Boolean, default: true },
})

const emit = defineEmits(['send'])

const store = useChatStore()
const { deepThink, webSearch, pendingAttachment, attachmentBusy, attachmentError, isStreaming } =
  storeToRefs(store)

const input = ref('')
const textareaRef = ref(null)
const fileRef = ref(null)

// 语音输入：浏览器原生 Web Speech API，零密钥、音频不出本机。
// 按特性检测隐藏入口 —— 不支持的浏览器（部分 Safari/Firefox）根本不显示麦克风按钮。
const { asrSupported, listening, error: asrError, startListening, stopListening } = useSpeech()

function toggleVoice() {
  if (listening.value) {
    stopListening()
    return
  }
  // 转写结果追加到输入框末尾，保留用户已敲的内容；停止后再决定是否发送。
  startListening((text) => {
    input.value = input.value.trim() ? `${input.value.trim()} ${text}` : text
    nextTick(autoResize)
  })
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

function handleSend() {
  const text = input.value.trim()
  if (!text || props.disabled || attachmentBusy.value) return
  emit('send', text)
}

/** 只在消息真正入列后清空；会话创建失败时保留草稿。 */
function clear() {
  input.value = ''
  nextTick(autoResize)
}

defineExpose({ clear })

function onKeydown(e) {
  // 输入法组合期间的 Enter 是「确认候选」而不是「发送」：`isComposing` 覆盖多数浏览器，
  // `keyCode === 229` 兜底 Safari 等不设该标记的场景。漏掉会让中文选字回车直接发出半截内容。
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault()
    handleSend()
  }
}

function clearAttachmentError() {
  attachmentError.value = ''
}

/** 选文件后立刻上传抽取文本 —— 抽取在服务端做，前端只拿到可预览的纯文本。 */
async function onFileChange(event) {
  const file = event.target.files?.[0]
  // 先清空 value：同一个文件连选两次也要能触发 change
  event.target.value = ''
  if (!file) return
  await store.attachFile(file)
}
</script>

<template>
  <div class="composer-wrap">
    <div class="composer" :class="{ busy: disabled }">
      <!-- 已选附件：显示文件名与抽取到的字数，避免「到底传上去没有」的疑问 -->
      <div v-if="pendingAttachment || attachmentBusy || attachmentError" class="attach-row">
        <span v-if="attachmentBusy" class="attach-chip">
          <AppIcon name="loader" :size="14" />
          正在读取附件…
        </span>
        <template v-else>
          <span v-if="pendingAttachment" class="attach-chip">
            <AppIcon name="file-text" :size="14" />
            <span class="attach-name">{{ pendingAttachment.name }}</span>
            <span class="attach-meta">{{ pendingAttachment.chars }} 字</span>
            <button
              class="attach-del"
              type="button"
              title="移除附件"
              aria-label="移除附件"
              @click="store.clearAttachment()"
            >
              <AppIcon name="x" :size="13" />
            </button>
          </span>
          <span v-if="attachmentError" class="attach-chip error">
            <AppIcon name="info" :size="14" />
            {{ attachmentError }}
            <button
              class="attach-del"
              type="button"
              title="清除提示"
              aria-label="清除附件错误提示"
              @click="clearAttachmentError"
            >
              <AppIcon name="x" :size="13" />
            </button>
          </span>
        </template>
      </div>

      <textarea
        ref="textareaRef"
        v-model="input"
        class="input-area"
        rows="1"
        maxlength="8000"
        placeholder="输入问题或检索需求"
        aria-label="输入问题或检索需求"
        :disabled="disabled"
        @keydown="onKeydown"
      />

      <div class="composer-foot">
        <div class="pills">
          <button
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
          <button
            class="pill"
            type="button"
            :disabled="attachmentBusy || disabled"
            title="上传 PDF、Word 或文本文件"
            @click="fileRef.click()"
          >
            <AppIcon name="upload-cloud" :size="14" />
            附件
          </button>
          <button
            v-if="asrSupported"
            class="pill"
            type="button"
            :class="{ on: listening }"
            :disabled="disabled"
            :title="listening ? '点击停止语音输入' : '用麦克风口述问题'"
            @click="toggleVoice"
          >
            <AppIcon :name="listening ? 'loader' : 'mic'" :size="14" />
            {{ listening ? '聆听中…' : '语音输入' }}
          </button>
          <input
            ref="fileRef"
            class="file-input"
            type="file"
            accept=".pdf,.docx,.txt,.md,.csv,.json"
            @change="onFileChange"
          />
        </div>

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
          :disabled="disabled || !input.trim() || attachmentBusy"
          :title="
            attachmentBusy ? '附件读取中' : isStreaming ? '另一会话正在生成' : disabled ? '请稍候' : '发送'
          "
          @click="handleSend"
        >
          <AppIcon name="send" :size="18" />
        </button>
      </div>
    </div>
    <!-- 语音错误单独成行：输入提示在窄屏会隐藏，而手机正是语音输入的主要场景。 -->
    <p v-if="asrError" class="voice-error" role="alert">{{ asrError }}</p>
    <p class="composer-hint">
      {{
        isStreaming && !streamingHere
          ? '另一会话正在生成，请先停止或等待完成'
          : 'Enter 发送 · Shift + Enter 换行'
      }}
    </p>
  </div>
</template>

<style scoped>
.composer-wrap {
  flex-shrink: 0;
  /* 左右内边距跟随会话列宽：输入框与上方的消息列共用 --chat-column 对齐。
     页头是例外（贴边），不跟这条列宽对齐。`max()` 保证窄屏时仍保留基础内边距。 */
  padding: var(--space-2) max(var(--space-4), calc((100% - var(--chat-column)) / 2)) var(--space-3);
}

.composer {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 10px 10px 8px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.composer:focus-within {
  border-color: var(--color-primary-text);
  box-shadow: 0 0 0 3px var(--color-primary-light);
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

/* 附件：本地文件选择框只作为触发点，界面用上面的胶囊呈现 */
.file-input {
  display: none;
}

.attach-row {
  padding: 0 2px 2px;
}

.attach-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 4px 8px;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.attach-chip.error {
  background: var(--color-error-bg);
  color: var(--color-error);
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

.attach-del:hover {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.pill:hover:not(:disabled) {
  background: var(--color-surface-hover);
}

.pill.on {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.pill:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.composer-hint {
  margin: 6px 0 0;
  text-align: center;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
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
  line-height: 1.5;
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
  width: 34px;
  height: 34px;
  border-radius: var(--radius-full);
  border: none;
  background: var(--color-primary-strong);
  color: #fff;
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

  .composer-hint {
    display: none;
  }
}
</style>
