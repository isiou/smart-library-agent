<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as knowledgeApi from '../api/knowledge'
import * as regulationApi from '../api/regulations'
import * as specialApi from '../api/specialCollection'
import * as latestNewsApi from '../api/latestNews'
import MarkdownContent from '../components/chat/MarkdownContent.vue'
import AppIcon from '../components/common/AppIcon.vue'
import { categoryLabel, collectionLabel, sourceLabel } from '../utils/displayLabels'
import { formatDate } from '../utils/format'
import { safeExternalUrl } from '../utils/url'

const route = useRoute()
const router = useRouter()
const entry = ref(null)
const loading = ref(true)
const error = ref('')
const sourceUrl = computed(() => safeExternalUrl(entry.value?.source_url || ''))

let loadSeq = 0

/**
 * 加载Source信息
 */
async function loadSource() {
  const ticket = ++loadSeq
  loading.value = true
  error.value = ''
  entry.value = null
  try {
    const { collection, id } = route.params
    let data = null
    if (collection === 'knowledge_entries') data = await knowledgeApi.getEntry(id)
    else if (collection === 'regulations') data = await regulationApi.getRegulation(id)
    else if (collection === 'special_collections') data = await specialApi.getItem(id)
    else if (collection === 'latest_news') data = await latestNewsApi.getLatestNews(id)
    else error.value = '不支持的来源类型'
    if (ticket === loadSeq) entry.value = data
  } catch (e) {
    if (ticket === loadSeq) {
      error.value = e.response?.status === 404 ? '这条来源不存在或已被移除' : '来源详情加载失败，请稍后重试'
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

/** goBack信息 */
function goBack() {
  if (window.history.state?.back) router.back()
  else router.push('/chat')
}

onMounted(loadSource)
watch(() => [route.params.collection, route.params.id], loadSource)
</script>

<template>
  <div class="source-page">
    <header class="source-page-header">
      <button type="button" class="back-button" @click="goBack">
        <AppIcon name="arrow-left" :size="17" />
        返回对话
      </button>
      <span>来源详情</span>
    </header>

    <section class="source-card">
      <div v-if="loading" class="source-state" role="status">正在加载来源内容…</div>
      <div v-else-if="error" class="source-state source-error" role="alert">
        <AppIcon name="info" :size="20" />
        <span>{{ error }}</span>
        <button class="btn btn-secondary btn-sm" type="button" @click="loadSource">重试</button>
      </div>
      <template v-else-if="entry">
        <div class="source-kicker">{{ collectionLabel(route.params.collection) }}</div>
        <h1>{{ entry.title || '未命名来源' }}</h1>
        <div class="source-metadata">
          <span v-if="entry.category">{{ categoryLabel(entry.category) }}</span>
          <span v-if="entry.source">{{ sourceLabel(entry.source) }}</span>
          <span v-if="entry.effective_date">生效日期：{{ entry.effective_date }}</span>
          <span v-if="entry.published_at"
            >发布日期：{{ formatDate(entry.published_at, { style: 'long' }) }}</span
          >
          <span v-if="entry.creator">{{ entry.creator }}</span>
        </div>
        <div v-if="entry.content_html" class="source-content source-html" v-html="entry.content_html"></div>
        <div v-else class="source-content">
          <MarkdownContent :text="entry.content || entry.description || '该来源暂无可展示的正文'" />
        </div>
        <a v-if="sourceUrl" class="original-link" :href="sourceUrl" target="_blank" rel="noopener noreferrer">
          查看原始网页
          <AppIcon name="upload-cloud" :size="14" />
        </a>
      </template>
    </section>
  </div>
</template>

<style scoped>
.source-page {
  min-height: calc(100vh - var(--navbar-height));
  padding: var(--space-6);
  background: var(--color-bg);
}
.source-page-header {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  max-width: 960px;
  margin: 0 auto 18px;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.back-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
}
.back-button:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}
.source-card {
  max-width: 960px;
  min-height: 240px;
  margin: 0 auto;
  padding: clamp(var(--space-5), 4vw, var(--space-10));
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-sm);
}
.source-kicker {
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
}
.source-card h1 {
  margin: 10px 0 var(--space-3);
  color: var(--color-text);
  font-size: clamp(22px, 3vw, 30px);
}
.source-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}
.source-metadata span {
  padding: var(--space-1) 9px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
}
.source-content {
  margin-top: 26px;
  color: var(--color-text);
  line-height: 1.8;
  overflow-wrap: anywhere;
}

.source-html :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: var(--space-3) 0;
}

.source-html :deep(th),
.source-html :deep(td) {
  padding: var(--space-2) 10px;
  border: 1px solid var(--color-border);
  text-align: left;
}

.source-html :deep(img) {
  max-width: 100%;
  height: auto;
  border-radius: var(--radius-md);
}
.source-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 200px;
  color: var(--color-text-muted);
}
.source-error {
  color: var(--color-error-text);
}
.original-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: var(--space-6);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
}

/** 外链悬停：给下划线，与 LatestNewsView 的 .original-link 同款 */
.original-link:hover {
  text-decoration: underline;
}
@media (max-width: 640px) {
  .source-page {
    padding: 14px;
  }
  .source-page-header {
    gap: 10px;
  }
}
</style>
