<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import { formatDateTime } from '../../utils/format'
import { safeExternalUrl } from '../../utils/url'

const props = defineProps({
  groups: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  syncedAt: { type: String, default: '' },
  stale: { type: Boolean, default: false },
})
const emit = defineEmits(['select', 'search'])

// 推荐区固定展示两行；列数按容器实际宽度计算，卡片数量取列数的两倍，避免末行留空。
const MAX_COLUMNS = 5
const ROWS = 2
const rootRef = ref(null)
const gridRef = ref(null)
const columnCount = ref(0)
let resizeObserver = null

const activeKind = ref('')
const activeGroup = computed(
  () => props.groups.find((group) => group.kind === activeKind.value) || props.groups[0] || null,
)
const isSearchGroup = computed(() => activeGroup.value?.kind === 'search')
// 后端快照里的链接也要过白名单：数据源的字段不能直接成为 href。
const moreUrl = computed(() => safeExternalUrl(activeGroup.value?.more_url))

const visibleItems = computed(() => {
  const items = activeGroup.value?.items || []
  const columns = columnCount.value
  if (!items.length || columns < 3) return items
  const targetColumns = Math.max(1, Math.min(columns, Math.floor(items.length / ROWS)))
  return items.slice(0, targetColumns * ROWS)
})

const gridStyle = computed(() => {
  const items = activeGroup.value?.items || []
  const columns = columnCount.value
  if (!items.length || columns < 3) return {}
  const targetColumns = Math.max(1, Math.min(columns, Math.floor(items.length / ROWS)))
  return { gridTemplateColumns: `repeat(${targetColumns}, minmax(0, 1fr))` }
})

function measureColumns() {
  const root = rootRef.value
  const grid = gridRef.value
  if (!root || !grid) return
  const styles = getComputedStyle(grid)
  const gap = Number.parseFloat(styles.columnGap) || 0
  const minWidth = Number.parseFloat(styles.getPropertyValue('--highlight-card-min')) || 268
  const count = Math.floor((root.clientWidth + gap) / (minWidth + gap))
  columnCount.value = Math.max(1, Math.min(MAX_COLUMNS, count))
}

function observeRoot() {
  const root = rootRef.value
  if (!root) return
  measureColumns()
  if (!resizeObserver) {
    resizeObserver = new ResizeObserver(measureColumns)
  }
  resizeObserver.observe(root)
}

watch(
  () => props.groups,
  (groups) => {
    if (!groups.some((group) => group.kind === activeKind.value)) {
      activeKind.value = groups[0]?.kind || ''
    }
  },
  { immediate: true },
)

watch(activeKind, () => nextTick(measureColumns))

onMounted(observeRoot)
onBeforeUnmount(() => resizeObserver?.disconnect())

function chooseGroup(group) {
  activeKind.value = group.kind
}

function moveGroup(delta) {
  if (!props.groups.length) return
  const index = props.groups.findIndex((group) => group.kind === activeGroup.value?.kind)
  if (index < 0) return
  const next = props.groups[(index + delta + props.groups.length) % props.groups.length]
  chooseGroup(next)
  nextTick(() => document.getElementById(`highlight-tab-${next.kind}`)?.focus())
}

function chooseItem(item) {
  if (!activeGroup.value) return
  if (isSearchGroup.value) {
    emit('search', item)
    return
  }
  emit('select', { group: activeGroup.value, item })
}

function itemCta(item) {
  if (isSearchGroup.value) return '去检索'
  return item.item_type === 'article' ? '打开文章' : '查看详情'
}

function itemCtaIcon(item) {
  return item.item_type === 'article' ? 'external-link' : 'arrow-right'
}
</script>

<template>
  <section
    v-if="loading || groups.length"
    ref="rootRef"
    class="highlights"
    aria-labelledby="highlights-title"
    :aria-busy="loading"
  >
    <div class="highlights-head">
      <div class="highlights-heading">
        <h2 id="highlights-title">热门与推荐</h2>
        <p class="highlights-sub">
          来自图书馆 OPAC 热门榜与官网书单<template v-if="groups.length">
            · {{ groups.length }} 个栏目</template
          >
        </p>
      </div>
      <div class="highlights-actions">
        <span v-if="syncedAt" class="highlights-sync">更新于 {{ formatDateTime(syncedAt) }}</span>
        <a v-if="moreUrl" class="highlights-more" :href="moreUrl" target="_blank" rel="noopener">
          查看更多
          <AppIcon name="external-link" :size="13" />
        </a>
      </div>
    </div>
    <p v-if="stale" class="highlights-stale">快照可能已过期，数据会在后台继续刷新。</p>

    <div v-if="loading && !groups.length" class="highlight-skeleton" aria-hidden="true">
      <div v-for="index in 3" :key="index" class="skeleton-card">
        <span class="skeleton-cover"></span>
        <span class="skeleton-lines">
          <span></span>
          <span></span>
          <span class="short"></span>
        </span>
      </div>
    </div>
    <template v-else-if="activeGroup">
      <div class="highlight-tabs" role="group" aria-label="热门与推荐栏目">
        <button
          v-for="group in groups"
          :id="`highlight-tab-${group.kind}`"
          :key="group.kind"
          type="button"
          class="highlight-tab"
          :class="{ 'is-active': group.kind === activeGroup.kind }"
          :aria-pressed="group.kind === activeGroup.kind"
          @click="chooseGroup(group)"
          @keydown.left.prevent="moveGroup(-1)"
          @keydown.right.prevent="moveGroup(1)"
        >
          {{ group.label }}
        </button>
      </div>

      <p v-if="activeGroup.description" class="highlight-desc">{{ activeGroup.description }}</p>

      <div ref="gridRef" :key="activeGroup.kind" class="highlight-grid" :style="gridStyle">
        <article
          v-for="(item, index) in visibleItems"
          :key="`${activeGroup.kind}-${item.rank}`"
          class="highlight-card"
          :style="{ '--highlight-delay': `${Math.min(index, 8) * 35}ms` }"
          :class="{ 'is-search': isSearchGroup, 'is-article': item.item_type === 'article' }"
          role="button"
          tabindex="0"
          :aria-label="
            isSearchGroup
              ? `检索 ${item.title}`
              : `查看 ${item.title}${item.item_type === 'article' ? '（外链文章）' : ' 详情'}`
          "
          @click="chooseItem(item)"
          @keydown.enter="chooseItem(item)"
          @keydown.space.prevent="chooseItem(item)"
        >
          <div
            v-if="!isSearchGroup"
            class="highlight-cover"
            :class="{ 'is-article': item.item_type === 'article' }"
          >
            <img
              v-if="item.cover_url && item.item_type !== 'article'"
              :src="item.cover_url"
              :alt="item.title"
              loading="lazy"
              decoding="async"
              referrerpolicy="no-referrer"
            />
            <AppIcon v-else :name="item.item_type === 'article' ? 'file-text' : 'book-open'" :size="26" />
          </div>
          <div class="highlight-info">
            <span class="highlight-rank" :class="{ 'is-top': item.rank <= 3 }">#{{ item.rank }}</span>
            <span v-if="item.item_type === 'article'" class="highlight-kind">文章 · 外链</span>
            <h3 :title="item.title">{{ item.title }}</h3>
            <p v-if="item.author" class="highlight-meta">{{ item.author }}</p>
            <p v-if="item.publisher || item.call_no" class="highlight-meta">
              <span v-if="item.publisher">{{ item.publisher }}</span>
              <span v-if="item.call_no">索书号 {{ item.call_no }}</span>
            </p>
            <div class="highlight-foot">
              <span v-if="item.metric_name" class="highlight-metric">
                {{ item.metric_name }} {{ item.metric_value }}
              </span>
              <span v-else-if="item.published_at" class="highlight-meta">{{ item.published_at }}</span>
              <span class="highlight-cta">
                {{ itemCta(item) }}
                <AppIcon :name="itemCtaIcon(item)" :size="12" />
              </span>
            </div>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>

<style scoped>
.highlights {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  padding-top: var(--space-2);
}

.highlights-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3) var(--space-4);
}

.highlights-heading {
  min-width: 0;
}

.highlights-head h2 {
  margin: 0;
  font-size: var(--text-xl);
  font-weight: 600;
}

.highlights-sub {
  margin: 4px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.highlights-actions {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  gap: var(--space-4);
}

.highlights-sync {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.highlights-more {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  text-decoration: none;
}

.highlights-more:hover {
  text-decoration: underline;
}

.highlights-stale {
  margin: 0;
  color: var(--color-warning-text);
  font-size: var(--text-xs);
}

.highlight-skeleton {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(268px, 1fr));
  gap: var(--space-3);
}

.skeleton-card {
  display: flex;
  gap: var(--space-3);
  min-height: 132px;
  padding: var(--space-4);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.skeleton-cover {
  flex: 0 0 60px;
  height: 86px;
  border-radius: var(--radius-sm);
  background: linear-gradient(
    100deg,
    var(--color-bg-subtle) 30%,
    var(--color-surface-hover) 50%,
    var(--color-bg-subtle) 70%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.4s ease-in-out infinite;
}

.skeleton-lines {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 9px;
  padding-top: 5px;
}

.skeleton-lines span {
  height: 10px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
}

.skeleton-lines span:nth-child(2) {
  width: 72%;
}

.skeleton-lines span.short {
  width: 44%;
  margin-top: auto;
}

.highlight-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.highlight-tabs::-webkit-scrollbar {
  display: none;
}

.highlight-tab {
  flex: 0 0 auto;
  padding: 7px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  white-space: nowrap;
  transition:
    border-color var(--transition-fast),
    background var(--transition-fast),
    color var(--transition-fast);
}

.highlight-tab:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.highlight-tab.is-active {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-weight: 600;
  box-shadow: 0 4px 12px var(--color-primary-ring);
}

.highlight-tab:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.highlight-desc {
  margin: -6px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.highlight-grid {
  --highlight-card-min: 268px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(var(--highlight-card-min), 1fr));
  gap: var(--space-3);
  animation: highlight-in 0.32s ease both;
}

.highlight-card {
  display: flex;
  align-items: stretch;
  gap: var(--space-3);
  min-width: 0;
  min-height: 132px;
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  cursor: pointer;
  animation: card-in 0.36s ease both;
  animation-delay: var(--highlight-delay, 0ms);
  transition:
    transform var(--transition-fast),
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.highlight-card:hover,
.highlight-card:focus-visible {
  transform: translateY(-2px);
  border-color: var(--color-primary-text);
  box-shadow: var(--shadow-md);
}

.highlight-card:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.highlight-cover {
  display: grid;
  place-items: center;
  flex: 0 0 60px;
  align-self: flex-start;
  height: 86px;
  overflow: hidden;
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-sm);
  background: linear-gradient(145deg, var(--color-primary-light), var(--color-bg-subtle));
  color: var(--color-primary-text);
}

.highlight-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform var(--transition-normal);
}

.highlight-card:hover .highlight-cover img,
.highlight-card:focus-visible .highlight-cover img {
  transform: scale(1.05);
}

.highlight-cover.is-article {
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
}

.highlight-info {
  display: flex;
  flex: 1;
  align-self: stretch;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.highlight-rank {
  align-self: flex-start;
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
}

.highlight-rank.is-top {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-weight: 700;
}

.highlight-kind {
  align-self: flex-start;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.highlight-card.is-article {
  min-height: 0;
}

.highlight-info h3 {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-base);
  font-weight: 600;
  line-height: 1.4;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.highlight-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px var(--space-2);
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: 1.45;
}

.highlight-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: auto;
  padding-top: var(--space-2);
  border-top: 1px dashed var(--color-border-light);
}

.highlight-metric {
  margin: 0;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: 600;
  white-space: nowrap;
}

.highlight-cta {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  gap: 4px;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: 600;
  white-space: nowrap;
}

.highlight-cta svg {
  transition: transform var(--transition-fast);
}

.highlight-card:hover .highlight-cta svg,
.highlight-card:focus-visible .highlight-cta svg {
  transform: translateX(2px);
}

.highlight-card.is-search {
  min-height: 0;
}

.highlight-card.is-search .highlight-info h3 {
  -webkit-line-clamp: 1;
}

@keyframes skeleton-shimmer {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: -100% 0;
  }
}

@keyframes highlight-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes card-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .highlight-grid,
  .highlight-card,
  .skeleton-cover {
    animation: none;
  }

  .highlight-cover img {
    transition: none;
  }

  .highlight-card:hover .highlight-cover img,
  .highlight-card:focus-visible .highlight-cover img {
    transform: none;
  }
}

@media (max-width: 767px) {
  .highlights-head {
    align-items: flex-start;
    flex-direction: column;
  }

  .highlights-actions {
    justify-content: space-between;
    width: 100%;
  }

  .highlight-tabs {
    flex-wrap: nowrap;
    overflow-x: auto;
    padding-bottom: 4px;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
    mask-image: linear-gradient(to right, #000 calc(100% - 20px), transparent);
  }

  .highlight-grid {
    grid-template-columns: 1fr;
  }

  .highlight-card {
    min-height: 0;
    padding: var(--space-3);
  }

  .highlight-cover {
    flex-basis: 56px;
    height: 80px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .highlight-card,
  .highlight-cta svg {
    transition: none;
  }

  .highlight-card:hover,
  .highlight-card:focus-visible {
    transform: none;
  }
}
</style>
