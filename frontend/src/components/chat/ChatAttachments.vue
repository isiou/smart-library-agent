<script setup>
/** 消息里的附件卡片：本地预览优先，历史消息按 id 取回原件 */
import { onBeforeUnmount, ref, watch } from 'vue'
import * as chatApi from '../../api/chat'
import AppIcon from '../common/AppIcon.vue'
import {
  attachmentIconName,
  attachmentSizeLabel,
  attachmentTone,
  attachmentTypeLabel,
} from '../../utils/attachmentMeta'

const props = defineProps({
  attachments: { type: Array, default: () => [] },
})

const previews = ref({})
const blobs = new Map()
const downloadedUrls = new Set()
const busy = ref('')
const error = ref('')

/** 判断图片信息 */
function isImage(item) {
  return attachmentTypeLabel(item) === '图片'
}

/** 抓取Blob信息 */
async function fetchBlob(item) {
  if (blobs.has(item.id)) return blobs.get(item.id)
  const blob = await chatApi.downloadAttachment(item.id)
  blobs.set(item.id, blob)
  return blob
}

/**
 * 加载Preview信息
 *
 * @param item 参数值
 */
async function loadPreview(item) {
  if (!isImage(item) || previews.value[item.id]) return
  if (item.previewUrl) {
    previews.value[item.id] = item.previewUrl
    return
  }
  if (!item.downloadable || !item.id) return
  try {
    const blob = await fetchBlob(item)
    const url = URL.createObjectURL(blob)
    downloadedUrls.add(url)
    previews.value[item.id] = url
  } catch {
    // 预览失败不报错：卡片退回类型图标，不影响正文阅读与下载重试
  }
}

watch(
  () => props.attachments,
  (list) => {
    for (const item of list || []) loadPreview(item)
  },
  { immediate: true, deep: true },
)

/** revoke信息 */
function revokeAll() {
  for (const url of downloadedUrls) URL.revokeObjectURL(url)
  downloadedUrls.clear()
  blobs.clear()
}

onBeforeUnmount(revokeAll)

/**
 * 下载信息
 *
 * @param item 参数值
 */
async function download(item) {
  if (!item.downloadable || !item.id || busy.value) return
  busy.value = item.id
  error.value = ''
  try {
    const blob = await fetchBlob(item)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = item.name || '附件'
    document.body.appendChild(link)
    link.click()
    link.remove()
    // 下载已经由浏览器接管，可以立即撤销；保留一帧避免点击事件尚未消费完
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch {
    error.value = '附件下载失败，请稍后重试'
  } finally {
    busy.value = ''
  }
}
</script>

<template>
  <div v-if="attachments.length" class="bubble-files">
    <button
      v-for="(item, index) in attachments"
      :key="item.id || `${item.name}-${index}`"
      class="bubble-file"
      :class="{ clickable: item.downloadable }"
      type="button"
      :title="item.downloadable ? `下载 ${item.name}` : item.name"
      :disabled="!item.downloadable || busy === item.id"
      @click="download(item)"
    >
      <img
        v-if="isImage(item) && previews[item.id]"
        class="bubble-file-thumb"
        :src="previews[item.id]"
        alt=""
      />
      <span v-else class="bubble-file-icon" :class="`tone-${attachmentTone(item)}`">
        <AppIcon :name="attachmentIconName(item)" :size="24" />
      </span>
      <span class="bubble-file-text">
        <span class="bubble-file-name">{{ item.name }}</span>
        <span class="bubble-file-type">
          {{ attachmentTypeLabel(item) }}
          <template v-if="attachmentSizeLabel(item.size)"> · {{ attachmentSizeLabel(item.size) }} </template>
        </span>
      </span>
    </button>
    <p v-if="error" class="bubble-file-error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.bubble-files {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  width: 100%;
}

/** 白底 + 发丝线 + 类型图标；用户气泡是浅蓝色，卡片浮在其上 */
.bubble-file {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: fit-content;
  min-width: 220px;
  max-width: 100%;
  padding: 10px var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  color: inherit;
  font-family: inherit;
  text-align: left;
  transition:
    border-color var(--transition-fast),
    background var(--transition-fast);
}

.bubble-file.clickable {
  cursor: pointer;
}

.bubble-file.clickable:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.bubble-file:disabled {
  cursor: default;
  opacity: 1;
}

.bubble-file-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.bubble-file-icon.tone-word {
  color: var(--color-primary-text);
}

.bubble-file-icon.tone-pdf {
  color: var(--color-error);
}

.bubble-file-icon.tone-image {
  color: var(--color-primary-text);
}

.bubble-file-icon.tone-text,
.bubble-file-icon.tone-file {
  color: var(--color-text-muted);
}

.bubble-file-thumb {
  width: 40px;
  height: 40px;
  border-radius: var(--radius-sm);
  object-fit: cover;
  flex-shrink: 0;
  background: var(--color-bg-subtle);
}

.bubble-file-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.bubble-file-name {
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bubble-file-type {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.bubble-file-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}
</style>
