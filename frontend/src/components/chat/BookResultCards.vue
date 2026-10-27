<script setup>
/**
 * 对话里的结构化书目卡片。
 *
 * 字段全部来自后端工具发布的 `cards` 数据，不由模型填写；推荐条目内嵌反馈按钮，
 * 反馈仍走 `POST /memory/recommendation/feedback`（按书名匹配最近的推荐记录）。
 * 后端会按正文引用顺序把推荐候选前置，卡片只负责展示，不从正文解析书目字段。
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as memoryApi from '../../api/memory'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel } from '../../utils/displayLabels'

const router = useRouter()

const props = defineProps({
  cards: { type: Array, default: () => [] },
  // 流式未结束时不给反馈：此时后端尚未收口，推荐记录可能还没落库。
  feedbackEnabled: { type: Boolean, default: true },
})

// 三种来源共用同一张书目卡：推荐、普通检索、馆藏位置。检索结果不是推荐，
// 因此不渲染反馈按钮。
const MODE_META = {
  recommend: { label: '候选书目', icon: 'book-open', unit: '本' },
  search: { label: '检索结果', icon: 'search', unit: '条' },
  location: { label: '馆藏位置', icon: 'map-pin', unit: '本' },
}

const feedbackGiven = ref({})
const feedbackPending = ref({})
const feedbackError = ref('')
// 后端已把正文提到的书排到最前；首屏展示 6 本（两列三行），其余按需展开，
// 避免候选书架再次变成一条很长的清单。
const expandedGroups = ref({})
const VISIBLE_LIMIT = 6

const groups = computed(() =>
  (props.cards || []).filter((card) => card?.kind === 'books' && card.items?.length > 0),
)

function modeMeta(mode) {
  return MODE_META[mode] || { label: '书目结果', icon: 'book-open', unit: '条' }
}

function visibleItems(card) {
  return expandedGroups.value[card.mode] ? card.items : card.items.slice(0, VISIBLE_LIMIT)
}

function hiddenCount(card) {
  return Math.max(0, card.items.length - VISIBLE_LIMIT)
}

function itemKey(card, item) {
  return `${card.mode}:${item.source || ''}:${item.book_id ?? item.marc_no ?? item.title}`
}

function metaText(item) {
  return [item.author, item.publisher, item.year, item.category ? categoryLabel(item.category) : '']
    .filter(Boolean)
    .join(' · ')
}

function holdingPlace(holding) {
  return [holding.location, holding.shelf].filter(Boolean).join(' ')
}

function statusBadge(status) {
  if (!status) return 'badge-info'
  if (/(不可|不外借|已借|借出|闭架)/.test(status)) return 'badge-error'
  if (/(可借|在馆|在架|可阅览)/.test(status)) return 'badge-success'
  return 'badge-info'
}

/** 卡片条目进入系统内书目详情；`from=chat` 供详情页的返回兜底。 */
function detailHref(item) {
  if (item.source === 'opac' && item.marc_no) {
    return `/books/detail/${encodeURIComponent(item.marc_no)}?source=opac&from=chat`
  }
  if (item.book_id) {
    return `/books/detail/${encodeURIComponent(item.book_id)}?source=db&from=chat`
  }
  return ''
}

function detailLabel(item) {
  return detailHref(item) ? `查看《${item.title}》的书目详情` : undefined
}

function onBookClick(event, item) {
  const href = detailHref(item)
  if (!href) return
  // 保留 Ctrl/Cmd/Shift/中键的原生行为（新标签页打开）；普通左键走 SPA 路由，
  // 这样浏览器返回能回到原来的对话，而不是整页重载。
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  router.push(href)
}

async function submitFeedback(card, item, interested) {
  const key = itemKey(card, item)
  if (feedbackGiven.value[key] !== undefined || feedbackPending.value[key]) return
  feedbackError.value = ''
  feedbackPending.value[key] = true
  try {
    await memoryApi.sendFeedback(item.title, interested)
    feedbackGiven.value[key] = interested
  } catch {
    feedbackError.value = '反馈未提交，请稍后重试'
  } finally {
    delete feedbackPending.value[key]
  }
}
</script>

<template>
  <section v-if="groups.length" class="book-results" aria-label="书目结果">
    <section v-for="card in groups" :key="card.mode" class="book-group" :class="`book-group--${card.mode}`">
      <header class="book-group-head">
        <AppIcon :name="modeMeta(card.mode).icon" :size="14" />
        <span class="book-group-label">{{ modeMeta(card.mode).label }}</span>
        <span class="book-group-count">{{ card.items.length }} {{ modeMeta(card.mode).unit }}</span>
      </header>
      <p v-if="card.mode === 'recommend'" class="book-group-hint">
        {{ card.featured_count ? '正文推荐已置顶 · 其余按入藏日期' : '按入藏日期排序' }}
      </p>

      <TransitionGroup name="book-item" tag="ul" class="book-list">
        <li
          v-for="(item, index) in visibleItems(card)"
          :key="`${itemKey(card, item)}:${index}`"
          class="book-item"
          :class="{
            'has-feedback': feedbackGiven[itemKey(card, item)] !== undefined,
          }"
        >
          <a
            class="book-main"
            :class="{ 'book-link': detailHref(item) }"
            :href="detailHref(item) || undefined"
            :aria-label="detailLabel(item)"
            @click="onBookClick($event, item)"
          >
            <div class="book-head">
              <span class="book-title" :title="item.title">《{{ item.title }}》</span>
              <span v-if="item.status" class="badge" :class="statusBadge(item.status)">{{
                item.status
              }}</span>
            </div>

            <p v-if="metaText(item)" class="book-meta" :title="metaText(item)">{{ metaText(item) }}</p>

            <div v-if="card.mode === 'location'" class="book-holdings">
              <template v-if="item.holdings && item.holdings.length">
                <div
                  v-for="(holding, holdingIndex) in item.holdings"
                  :key="`${holdingPlace(holding)}:${holding.barcode || holdingIndex}`"
                  class="holding-row"
                >
                  <span class="holding-place">{{ holdingPlace(holding) || '馆藏地未知' }}</span>
                  <span v-if="holding.status" class="badge" :class="statusBadge(holding.status)">{{
                    holding.status
                  }}</span>
                  <span v-if="holding.call_no" class="holding-call">索书号 {{ holding.call_no }}</span>
                  <span v-if="holding.barcode" class="holding-code">条码 {{ holding.barcode }}</span>
                </div>
                <p v-if="item.holdings_total > item.holdings.length" class="holding-more">
                  另有 {{ item.holdings_total - item.holdings.length }} 条复本，可在书目详情中查看
                </p>
              </template>
              <div v-else class="holding-row">
                <span class="holding-place">{{ item.location || '暂无复本记录' }}</span>
                <span v-if="item.call_no" class="holding-call">索书号 {{ item.call_no }}</span>
              </div>
            </div>

            <div v-else-if="item.call_no || item.location" class="book-facts">
              <span v-if="item.call_no" class="book-fact book-fact--call">索书号 {{ item.call_no }}</span>
              <span v-if="item.location" class="book-fact">{{ item.location }}</span>
            </div>
          </a>

          <div v-if="card.mode === 'recommend'" class="book-feedback">
            <button
              type="button"
              class="feedback-btn"
              :class="{ active: feedbackGiven[itemKey(card, item)] === true }"
              :aria-pressed="feedbackGiven[itemKey(card, item)] === true"
              :disabled="
                !feedbackEnabled ||
                feedbackGiven[itemKey(card, item)] !== undefined ||
                feedbackPending[itemKey(card, item)]
              "
              @click="submitFeedback(card, item, true)"
            >
              感兴趣
            </button>
            <button
              type="button"
              class="feedback-btn feedback-btn-no"
              :class="{ active: feedbackGiven[itemKey(card, item)] === false }"
              :aria-pressed="feedbackGiven[itemKey(card, item)] === false"
              :disabled="
                !feedbackEnabled ||
                feedbackGiven[itemKey(card, item)] !== undefined ||
                feedbackPending[itemKey(card, item)]
              "
              @click="submitFeedback(card, item, false)"
            >
              不感兴趣
            </button>
          </div>
        </li>
      </TransitionGroup>

      <button
        v-if="hiddenCount(card) > 0"
        type="button"
        class="book-more"
        :aria-expanded="expandedGroups[card.mode] === true"
        @click="expandedGroups[card.mode] = !expandedGroups[card.mode]"
      >
        {{ expandedGroups[card.mode] ? '收起书目' : `展开其余 ${hiddenCount(card)} 本` }}
      </button>
    </section>

    <p v-if="feedbackError" class="book-feedback-error" role="alert">{{ feedbackError }}</p>
  </section>
</template>

<style scoped>
.book-results {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 2px;
  /* 按卡片自身宽度切换列数：侧栏展开或窄窗口下，视口宽度并不等于对话列宽。 */
  container-type: inline-size;
}

.book-group {
  padding: 10px 12px;
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.book-group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 600;
}

.book-group-label {
  color: var(--color-text-secondary);
}

.book-group-count {
  margin-left: auto;
  font-weight: 500;
  opacity: 0.75;
}

.book-group-hint {
  margin: 2px 0 0;
  color: var(--color-text-muted);
  font-size: 11px;
  line-height: 1.4;
}

/* 推荐与检索是多条书目，用两列书架缩短纵向长度；馆藏位置通常只有一两条，
   保留单列以完整展示复本。 */
.book-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  margin: 0;
  padding: 8px 0 0;
  list-style: none;
}

.book-group--location .book-list {
  grid-template-columns: 1fr;
  gap: 0;
}

.book-item {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.book-group--location .book-item {
  padding: 10px 2px;
  border-radius: 0;
  background: transparent;
}

.book-group--location .book-item + .book-item {
  border-top: 1px solid var(--color-border-light);
}

.book-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  color: inherit;
  text-decoration: none;
}

.book-link {
  cursor: pointer;
}

.book-link:hover .book-title {
  color: var(--color-primary-text);
}

.book-link:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}

.book-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.book-title {
  display: -webkit-box;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  overflow-wrap: anywhere;
  font-size: var(--text-sm);
  font-weight: 600;
  line-height: 1.5;
  transition: color var(--transition-fast);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.book-head .badge {
  flex: 0 0 auto;
  margin-top: 1px;
}

.book-meta {
  margin: 0;
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.book-holdings {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 2px;
}

.holding-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: 1.5;
}

.holding-place {
  font-weight: 500;
}

.holding-call,
.holding-code {
  color: var(--color-text-muted);
}

.holding-more {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 11px;
}

.book-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 0;
}

.book-fact {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: 11px;
  line-height: 1.5;
}

.book-fact--call {
  overflow: hidden;
  font-family: var(--font-mono);
  letter-spacing: 0.01em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 反馈放在卡片底部。桌面端在悬停或键盘聚焦时以浮层出现，不预留一行高度；
   触屏没有 hover，按钮保持常显。所有推荐条目行为一致，已反馈的条目继续显示。 */
.book-feedback {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  margin-top: auto;
  padding-top: 6px;
  border-top: 1px solid var(--color-border-light);
}

.feedback-btn {
  padding: 2px 9px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    border-color var(--transition-fast),
    color var(--transition-fast);
}

.feedback-btn:hover:not(:disabled) {
  border-color: var(--color-primary-text);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

.feedback-btn.active {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.feedback-btn-no.active {
  border-color: var(--color-error);
  background: var(--color-error-bg);
  color: var(--color-error);
}

.feedback-btn:disabled {
  opacity: 0.55;
  cursor: default;
}

@media (hover: hover) and (pointer: fine) {
  /* 缺少索书号时卡片会更矮；留出底部空间，浮层不会压住标题或元信息。 */
  .book-group--recommend .book-item {
    min-height: 84px;
  }

  .book-feedback {
    position: absolute;
    right: 8px;
    bottom: 6px;
    z-index: 1;
    padding: 2px 0 0 10px;
    border-top: 0;
    border-radius: var(--radius-full);
    background: var(--color-surface);
    box-shadow: -10px 0 10px var(--color-surface);
    opacity: 0;
    transform: translateY(2px);
    pointer-events: none;
    transition:
      opacity var(--transition-fast),
      transform var(--transition-fast);
  }

  .book-item:hover .book-feedback,
  .book-item:focus-within .book-feedback,
  .book-item.has-feedback .book-feedback {
    opacity: 1;
    transform: none;
    pointer-events: auto;
  }
}

.book-more {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  margin-top: 8px;
  padding: 6px 0 0;
  border: 0;
  border-top: 1px solid var(--color-border-light);
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
}

.book-more:hover {
  color: var(--color-primary);
}

.book-feedback-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

/* 展开/收起时让新增书目淡入并让位移动画收尾，而不是整块列表突然变长。 */
.book-item-move {
  transition: transform 180ms ease;
}

.book-item-enter-active,
.book-item-leave-active {
  transition:
    opacity 160ms ease,
    transform 160ms ease;
}

.book-item-enter-from,
.book-item-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

@container (max-width: 640px) {
  .book-list {
    grid-template-columns: 1fr;
    gap: 6px;
  }

  .book-group {
    padding: 10px;
  }

  .book-item {
    padding: 8px 10px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .book-feedback,
  .book-item-move,
  .book-item-enter-active,
  .book-item-leave-active {
    transition: none;
  }
}
</style>
