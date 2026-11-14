<script setup>
/** 书目详情页：从对话书目卡片进入，展示 OPAC 或本地馆藏详情。 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as booksApi from '../api/books'
import * as catalogApi from '../api/catalog'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import { bookStatusMeta, holdingStatusBadge } from '../utils/displayLabels'
import { shelfText as formatShelfText } from '../utils/format'
import { buildHoldingLocateQuery } from '../utils/layoutLocate'

const route = useRoute()
const router = useRouter()

const book = ref(null)
const loading = ref(true)
const error = ref('')
let requestSeq = 0

const isOnline = computed(() => route.query.source === 'opac')

/**
 * 平面图定位参数。
 *
 * 线上模式优先带馆藏地原文（如「三楼嘉庚新书022架」）：布局页能用它给出目录楼层/架号，
 * 只有索书号时只能按分类号做示意兜底。两者都给，让布局页按目录优先规则决定精度。
 */
const locateQuery = computed(() => {
  const holding = (book.value?.holdings || []).find((item) => item.shelf || item.location)
  return buildHoldingLocateQuery(holding, book.value?.call_no)
})

/** 线上复本逐条定位；location 提供楼层，shelf 提供具体架号。 */
function holdingLocateQuery(holding) {
  return buildHoldingLocateQuery(holding, book.value?.call_no)
}

const showGlobalLocate = computed(
  () => Boolean(locateQuery.value) && (!isOnline.value || !book.value?.holdings?.length),
)

const availability = computed(() => {
  const value = book.value
  if (!isOnline.value || !value) return ''
  if (value.total_holdings) {
    return `可借 ${value.available_holdings || 0} / 共 ${value.total_holdings} 本`
  }
  return '馆藏状态以 OPAC 为准'
})

const availabilityBadge = computed(() => {
  const value = book.value
  if (!value?.total_holdings) return 'badge-info'
  return value.available_holdings ? 'badge-success' : 'badge-warning'
})

const detailFields = computed(() => {
  const value = book.value
  if (!value) return []
  const fields = [
    { label: '作者', value: value.author },
    { label: '出版社', value: value.publisher },
    { label: '出版年', value: value.pub_year },
    { label: 'ISBN', value: value.isbn },
    { label: '分类', value: value.category },
    { label: '文献类型', value: isOnline.value ? value.doc_type : '' },
    { label: '索书号', value: value.call_no, mono: true },
    { label: '书目记录号', value: value.marc_no, mono: true },
    { label: '丛编', value: isOnline.value ? value.series : '' },
    { label: '载体形态', value: isOnline.value ? value.physical : '' },
    { label: '主题', value: isOnline.value ? value.subjects : '' },
    { label: '架位', value: isOnline.value ? '' : formatShelfText(book.value) },
  ]
  return fields.filter((field) => field.value)
})

async function load() {
  const ticket = ++requestSeq
  loading.value = true
  error.value = ''
  try {
    const id = String(route.params.id)
    const data = isOnline.value ? await catalogApi.getCatalogBook(id) : await booksApi.getBook(id)
    if (ticket !== requestSeq) return
    book.value = data
  } catch (e) {
    if (ticket !== requestSeq) return
    book.value = null
    error.value = extractErrorMessage(e, '加载书目详情失败')
  } finally {
    if (ticket === requestSeq) loading.value = false
  }
}

onMounted(load)

watch(
  () => [route.params.id, route.query.source],
  () => load(),
)

/** 同一标签页内返回上一页（即原对话）；新标签页没有历史时回到对话页。 */
function goBack() {
  if (window.history.state?.back) router.back()
  else router.push(route.query.from === 'chat' ? '/chat' : '/books')
}
</script>

<template>
  <div class="book-detail-page">
    <button class="back-btn" type="button" @click="goBack">
      <AppIcon name="arrow-left" :size="14" />
      <span>返回</span>
    </button>

    <p class="detail-eyebrow">{{ isOnline ? 'OPAC 书目' : '馆藏书目' }}</p>
    <h1>{{ book?.title || '书目详情' }}</h1>

    <p v-if="loading" class="detail-status" role="status">正在载入书目详情…</p>
    <div v-else-if="error" class="detail-status error" role="alert">
      <span>{{ error }}</span>
      <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
    </div>

    <template v-else-if="book">
      <div class="detail-badges">
        <span v-if="isOnline" class="badge" :class="availabilityBadge">{{ availability }}</span>
        <span v-else class="badge" :class="bookStatusMeta(book.status).badge">
          {{ bookStatusMeta(book.status).label }}
        </span>
        <router-link v-if="showGlobalLocate" class="locate-link" :to="{ name: 'layout', query: locateQuery }">
          <AppIcon name="layers" :size="14" />
          在平面图上定位
        </router-link>
      </div>

      <section class="detail-panel">
        <dl class="detail-list">
          <template v-for="field in detailFields" :key="field.label">
            <dt>{{ field.label }}</dt>
            <dd :class="{ mono: field.mono }">{{ field.value }}</dd>
          </template>
        </dl>
        <p v-if="book.description" class="detail-description">{{ book.description }}</p>
      </section>

      <section v-if="isOnline && book.holdings?.length" class="detail-panel">
        <h2>馆藏复本</h2>
        <ul class="holding-list">
          <li
            v-for="(holding, index) in book.holdings"
            :key="`${holding.barcode || holding.call_no || index}`"
          >
            <div class="holding-main">
              <span class="holding-place">
                {{ holding.location || '馆藏地未知' }}
                <template v-if="holding.shelf"> · {{ holding.shelf }}</template>
              </span>
              <span class="badge" :class="holdingStatusBadge(holding.status)">
                {{ holding.status || '状态未知' }}
              </span>
              <router-link
                v-if="holdingLocateQuery(holding)"
                class="locate-link holding-locate"
                :to="{ name: 'layout', query: holdingLocateQuery(holding) }"
                :aria-label="`定位 ${holding.location || ''} ${holding.shelf || ''}`.trim()"
              >
                <AppIcon name="target" :size="13" />
                定位
              </router-link>
            </div>
            <div class="holding-meta">
              <span v-if="holding.call_no">索书号 {{ holding.call_no }}</span>
              <span v-if="holding.barcode">条码号 {{ holding.barcode }}</span>
            </div>
          </li>
        </ul>
      </section>
      <p v-else-if="isOnline" class="detail-note">在线目录暂未返回馆藏复本信息。</p>

      <div class="detail-actions">
        <button class="btn btn-secondary" type="button" @click="goBack">
          {{ route.query.from === 'chat' ? '返回对话' : '返回检索' }}
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.book-detail-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  padding: var(--space-5) var(--space-4) var(--space-8);
}

.back-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.back-btn:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.detail-eyebrow {
  margin: var(--space-4) 0 0;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

h1 {
  margin: var(--space-1) 0 var(--space-4);
  color: var(--color-text);
  font-size: var(--text-display-sm);
  font-weight: var(--weight-regular);
  line-height: 1.45;
  overflow-wrap: anywhere;
}

h2 {
  margin: 0 0 var(--space-3);
  color: var(--color-text);
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
}

.detail-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

/* 定位入口做成轻量文字链接：它是"顺路看一眼"的动作，不该和借阅状态抢注意力。 */
.locate-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
  padding: 4px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  transition:
    border-color var(--transition-fast),
    color var(--transition-fast),
    background var(--transition-fast);
}

.locate-link:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.detail-panel {
  margin-bottom: var(--space-4);
  padding: var(--space-4);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.detail-list {
  display: grid;
  grid-template-columns: 104px minmax(0, 1fr);
  gap: 8px 16px;
  margin: 0;
}

.detail-list dt {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-loose);
}

.detail-list dd {
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-sm);
  line-height: var(--leading-loose);
  overflow-wrap: anywhere;
}

.mono {
  font-family: var(--font-mono);
}

.detail-description {
  margin: var(--space-4) 0 0;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.8;
  white-space: pre-wrap;
}

.holding-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.holding-list li {
  padding: 10px 0;
  border-top: 1px solid var(--color-border-light);
}

.holding-list li:first-child {
  padding-top: 0;
  border-top: 0;
}

.holding-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.holding-place {
  color: var(--color-text);
  font-size: var(--text-sm);
}

.holding-locate {
  padding: 2px 8px;
}

.holding-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: var(--space-1);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.detail-status {
  margin: var(--space-4) 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.detail-status.error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-error-text);
}

.detail-note {
  margin: 0 0 var(--space-4);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.detail-actions {
  display: flex;
  justify-content: flex-start;
  padding-top: var(--space-2);
}

@media (max-width: 560px) {
  .book-detail-page {
    padding: var(--space-4) var(--space-3) var(--space-6);
  }

  .detail-panel {
    padding: var(--space-3);
  }

  .detail-list {
    grid-template-columns: 1fr;
    gap: 2px;
  }

  .detail-list dd {
    margin-bottom: var(--space-2);
  }
}
</style>
