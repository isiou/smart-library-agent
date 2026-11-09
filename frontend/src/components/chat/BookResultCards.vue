<script setup>
/**
 * 对话里的结构化书目卡片。
 *
 * 字段全部来自后端工具发布的 `cards` 数据，不由模型填写；推荐条目内嵌反馈按钮，
 * 反馈仍走 `POST /memory/recommendation/feedback`（按书名匹配最近的推荐记录）。
 * 后端会按正文引用顺序把推荐候选前置，卡片只负责展示，不从正文解析书目字段。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import * as memoryApi from '../../api/memory'
import { getCatalogHoldings } from '../../api/catalog'
import AppIcon from '../common/AppIcon.vue'
import { categoryLabel } from '../../utils/displayLabels'
import { scrollBehavior } from '../../utils/motion'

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
// 推荐与检索改成横向书架：一屏 2 本、左右拖动/滑动浏览，避免多行卡片把对话
// 拉得很长。馆藏位置需要看复本，仍保留单列与展开。
const LOCATION_VISIBLE_LIMIT = 6
const CAROUSEL_PREFETCH = 2
const expandedGroups = ref({})

const groups = computed(() =>
  (props.cards || []).filter((card) => card?.kind === 'books' && card.items?.length > 0),
)

function modeMeta(mode) {
  return MODE_META[mode] || { label: '书目结果', icon: 'book-open', unit: '条' }
}

function visibleItems(card) {
  if (card.mode !== 'location') return card.items
  return expandedGroups.value[card.mode] ? card.items : card.items.slice(0, LOCATION_VISIBLE_LIMIT)
}

function hiddenCount(card) {
  if (card.mode !== 'location') return 0
  return Math.max(0, card.items.length - LOCATION_VISIBLE_LIMIT)
}

function itemKey(card, item) {
  return `${card.mode}:${item.source || ''}:${item.book_id ?? item.marc_no ?? item.title}`
}

function metaText(item) {
  return [item.author, item.publisher, item.year, item.category ? categoryLabel(item.category) : '']
    .filter(Boolean)
    .join(' · ')
}

/** 推荐/检索卡片的作者行；出版社单独占一行，避免被长作者名挤掉。 */
function bylineText(item) {
  return [item.author, item.year, item.category ? categoryLabel(item.category) : '']
    .filter(Boolean)
    .join(' · ')
}

/** “按索书号 X 排架”只是架位回退说明，不再与索书号并排重复。 */
function displayLocation(item) {
  const location = (item.location || '').trim()
  if (!location) return ''
  const callNo = (item.call_no || '').trim()
  if (callNo && location.includes(callNo) && location.includes('按索书号')) return ''
  return location
}

// 在线书目检索接口只返回书目字段，不返回复本；卡片按需查询馆藏，
// 让“是否有馆藏”在列表里可见，同时不把 N 次 OPAC 请求塞进对话工具。
const onlineHoldings = ref({})

function holdingBadge(item) {
  if (item?.source !== 'opac' || !item.marc_no) return null
  const state = onlineHoldings.value[item.marc_no]
  if (!state || state.loading) {
    return { label: '馆藏…', tone: 'badge-info', title: '正在查询在线馆藏' }
  }
  if (state.error) {
    return { label: '馆藏未知', tone: 'badge-info', title: '在线馆藏查询失败，可点击重试', retry: true }
  }
  if (state.total > 0) {
    return {
      label: `馆藏 ${state.total}`,
      tone: state.available > 0 ? 'badge-success' : 'badge-info',
      title: `在线馆藏共 ${state.total} 册，可借 ${state.available} 册`,
    }
  }
  return { label: '无馆藏', tone: 'badge-error', title: '在线目录暂无复本记录' }
}

function loadOnlineHolding(item) {
  if (item?.source !== 'opac' || !item.marc_no) return
  const key = item.marc_no
  const current = onlineHoldings.value[key]
  if (current && (current.loading || current.loaded)) return
  onlineHoldings.value[key] = { loading: true }
  getCatalogHoldings(key)
    .then((holdings) => {
      const rows = Array.isArray(holdings) ? holdings : []
      onlineHoldings.value[key] = {
        loading: false,
        loaded: true,
        total: rows.length,
        available: rows.filter((row) => /可借/.test(row.status || '')).length,
      }
    })
    .catch(() => {
      onlineHoldings.value[key] = { loading: false, loaded: true, error: true }
    })
}

/** 就地重试：先丢掉失败结果，再走一遍现有查询，不跳详情页也不新增 API。 */
function retryOnlineHolding(item) {
  const key = item?.marc_no
  if (!key) return
  delete onlineHoldings.value[key]
  loadOnlineHolding(item)
}

function loadHoldingsForCard(card) {
  if (card.mode === 'location') return
  // 横向书架只先查首屏两张；其余在滚动到附近时再查。
  for (const item of card.items.slice(0, CAROUSEL_PREFETCH)) loadOnlineHolding(item)
}

function loadVisibleOnlineHoldings() {
  for (const card of groups.value) loadHoldingsForCard(card)
}

// 历史回放里每条消息都是独立组件；只看当前可见的卡片组，避免打开长会话
// 时为每条消息各发 2 条 OPAC 请求。
const rootRef = ref(null)
let groupObserver = null

function observeGroups() {
  if (!groupObserver || !rootRef.value) return
  for (const element of rootRef.value.querySelectorAll('.book-group')) {
    groupObserver.observe(element)
  }
}

function setupGroupObserver() {
  if (typeof IntersectionObserver === 'undefined') {
    loadVisibleOnlineHoldings()
    return
  }
  groupObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        const card = groups.value.find((item) => item.mode === entry.target.dataset.mode)
        if (card) loadHoldingsForCard(card)
        groupObserver?.unobserve(entry.target)
      }
    },
    { rootMargin: '120px' },
  )
  observeGroups()
}

function loadOnlineHoldingsAround(event, card) {
  if (card.mode === 'location') return
  const list = event.currentTarget
  const items = card.items || []
  if (!items.length) return
  const first = list.querySelector('.book-item')
  const itemWidth = (first?.getBoundingClientRect().width || list.clientWidth / 2) + 6
  const start = Math.max(0, Math.floor(list.scrollLeft / itemWidth) - 1)
  const end = Math.min(items.length, Math.ceil((list.scrollLeft + list.clientWidth) / itemWidth) + 1)
  for (const item of items.slice(start, end)) loadOnlineHolding(item)
}

// 桌面用鼠标拖动横向书架；触屏保留浏览器原生的横向滑动。
const DRAG_THRESHOLD = 4
const dragState = ref({
  active: false,
  mode: null,
  startX: 0,
  startScroll: 0,
  moved: false,
  suppressClick: false,
  pointerId: null,
  captured: false,
})

function onCarouselPointerDown(event, card) {
  dragState.value.suppressClick = false
  if (card.mode === 'location' || event.pointerType !== 'mouse' || event.button !== 0) return
  if (event.target?.closest?.('button, input, textarea, select')) return
  const list = event.currentTarget
  dragState.value = {
    active: true,
    mode: card.mode,
    startX: event.clientX,
    startScroll: list.scrollLeft,
    moved: false,
    suppressClick: false,
    pointerId: event.pointerId,
    captured: false,
  }
}

function onCarouselPointerMove(event, card) {
  const state = dragState.value
  if (!state.active || state.mode !== card.mode) return
  const delta = event.clientX - state.startX
  if (!state.moved && Math.abs(delta) < DRAG_THRESHOLD) return
  if (!state.moved) {
    state.moved = true
    // 只有确认是拖动后才捕获指针。按下即捕获会把普通点击的 click 目标
    // 重定向到滚动容器，书目链接就再也收不到点击了。
    try {
      event.currentTarget.setPointerCapture?.(state.pointerId)
      state.captured = true
    } catch {
      /* 指针已释放时忽略 */
    }
  }
  event.preventDefault()
  event.currentTarget.scrollLeft = state.startScroll - delta
}

function finishCarouselDrag(event, card) {
  const state = dragState.value
  if (!state.active || state.mode !== card.mode) return
  if (state.captured) {
    try {
      event.currentTarget.releasePointerCapture?.(state.pointerId)
    } catch {
      /* 指针已释放时忽略 */
    }
  }
  state.active = false
  state.mode = null
  state.captured = false
  state.suppressClick = state.moved
}

function leaveCarousel(event, card) {
  // 捕获指针后离开边界仍要继续拖动；只有尚未开始拖动时清理按下状态。
  if (dragState.value.captured) return
  finishCarouselDrag(event, card)
}

function onCarouselClick(event) {
  if (!dragState.value.suppressClick) return
  dragState.value.suppressClick = false
  // 拖动结束时浏览器仍会补发一次 click；不能让它打开书目详情。
  event.preventDefault()
  event.stopPropagation()
}

function scrollBooks(event, direction) {
  const list = event.currentTarget.closest('.book-group')?.querySelector('.book-track--carousel')
  if (!list) return
  list.scrollBy({
    left: direction * Math.max(160, list.clientWidth / 2),
    behavior: scrollBehavior(),
  })
}

const visibleOnlineSignature = computed(() =>
  groups.value
    .filter((card) => card.mode !== 'location')
    .flatMap((card) =>
      card.items.filter((item) => item.source === 'opac' && item.marc_no).map((item) => item.marc_no),
    )
    .join('|'),
)

onMounted(() => {
  setupGroupObserver()
  nextTick(observeGroups)
})
watch(visibleOnlineSignature, () => {
  if (groupObserver) nextTick(observeGroups)
  else loadVisibleOnlineHoldings()
})
onBeforeUnmount(() => groupObserver?.disconnect())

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

/**
 * 馆藏位置卡片点「查看平面图」跳到布局页。
 *
 * 这个卡片整块是一个 `<a>`（外层指向书目详情），所以这里必须
 * preventDefault + stopPropagation：否则会同时触发外层的跳转。
 */
function onMapClick(event, item) {
  const callNo = (item.call_no || '').trim()
  if (!callNo) return
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  event.stopPropagation()
  // 有馆藏地时一并带上，布局页才能用目录架号而不是只做分类号兜底。
  const holding = (item.holdings || []).find((row) => row.shelf || row.location)
  const query = { call_no: callNo }
  if (holding) query.shelf = [holding.location, holding.shelf].filter(Boolean).join(' ')
  router.push({ name: 'layout', query })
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
    // 按钮被「已记录」状态替换后，把焦点交给状态 pill，避免键盘位置落回 body。
    await nextTick()
    feedbackRefs.get(key)?.focus()
  } catch {
    feedbackError.value = '反馈未提交，请稍后重试'
  } finally {
    delete feedbackPending.value[key]
  }
}

const feedbackRefs = new Map()

function setFeedbackRef(key, el) {
  if (el) feedbackRefs.set(key, el)
  else feedbackRefs.delete(key)
}
</script>

<template>
  <section v-if="groups.length" ref="rootRef" class="book-results" aria-label="书目结果">
    <section
      v-for="card in groups"
      :key="card.mode"
      class="book-group"
      :class="`book-group--${card.mode}`"
      :data-mode="card.mode"
    >
      <header class="book-group-head">
        <AppIcon :name="modeMeta(card.mode).icon" :size="14" />
        <span class="book-group-label">{{ modeMeta(card.mode).label }}</span>
        <span class="book-group-count">{{ card.items.length }} {{ modeMeta(card.mode).unit }}</span>
        <div v-if="card.mode !== 'location' && card.items.length > 2" class="book-carousel-nav">
          <button
            type="button"
            class="book-scroll-btn"
            aria-label="向前浏览书目"
            @click="scrollBooks($event, -1)"
          >
            <AppIcon name="arrow-left" :size="13" />
          </button>
          <button
            type="button"
            class="book-scroll-btn"
            aria-label="向后浏览书目"
            @click="scrollBooks($event, 1)"
          >
            <AppIcon name="arrow-right" :size="13" />
          </button>
        </div>
      </header>

      <div
        class="book-track"
        :class="{
          'book-track--carousel': card.mode !== 'location',
          'is-dragging': dragState.active && dragState.mode === card.mode,
        }"
        :tabindex="card.mode === 'location' ? undefined : 0"
        @scroll="loadOnlineHoldingsAround($event, card)"
        @pointerdown="onCarouselPointerDown($event, card)"
        @pointermove="onCarouselPointerMove($event, card)"
        @pointerup="finishCarouselDrag($event, card)"
        @pointercancel="finishCarouselDrag($event, card)"
        @pointerleave="leaveCarousel($event, card)"
        @click.capture="onCarouselClick"
      >
        <TransitionGroup
          name="book-item"
          tag="ul"
          class="book-list"
          :class="{ 'book-list--carousel': card.mode !== 'location' }"
        >
          <li
            v-for="item in visibleItems(card)"
            :key="itemKey(card, item)"
            class="book-item"
            :class="{
              'has-feedback': feedbackGiven[itemKey(card, item)] !== undefined,
            }"
          >
            <div class="book-main">
              <a
                class="book-link-area"
                :class="{ 'book-link': detailHref(item) }"
                :href="detailHref(item) || undefined"
                draggable="false"
                :aria-label="detailLabel(item)"
                @click="onBookClick($event, item)"
              >
                <div class="book-head">
                  <span class="book-title" :title="item.title">《{{ item.title }}》</span>
                  <span v-if="item.status" class="badge" :class="statusBadge(item.status)">{{
                    item.status
                  }}</span>
                  <template v-if="card.mode !== 'location' && holdingBadge(item)">
                    <span class="badge" :class="holdingBadge(item).tone" :title="holdingBadge(item).title">{{
                      holdingBadge(item).label
                    }}</span>
                  </template>
                </div>

                <template v-if="card.mode === 'location'">
                  <p v-if="metaText(item)" class="book-meta" :title="metaText(item)">
                    {{ metaText(item) }}
                  </p>
                </template>
                <template v-else>
                  <p class="book-meta" :title="bylineText(item) || undefined">
                    {{ bylineText(item) || '作者信息未录入' }}
                  </p>
                  <p class="book-publisher" :title="item.publisher || undefined">
                    <span class="book-field-label">出版社</span>
                    <span class="book-publisher-value">{{ item.publisher || '—' }}</span>
                  </p>
                </template>
              </a>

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
                <button
                  v-if="item.call_no"
                  type="button"
                  class="holding-map-hint"
                  @click="onMapClick($event, item)"
                >
                  <AppIcon name="layers" :size="12" />
                  查看平面图
                </button>
              </div>
            </div>

            <div v-if="card.mode !== 'location'" class="book-bottom">
              <a
                class="book-facts"
                :href="detailHref(item) || undefined"
                :aria-label="detailLabel(item)"
                draggable="false"
                @click="onBookClick($event, item)"
              >
                <span class="book-field-label">索书号</span>
                <span class="book-fact--call" :title="item.call_no || undefined">{{
                  item.call_no || '—'
                }}</span>
                <span v-if="displayLocation(item)" class="book-location" :title="displayLocation(item)">
                  {{ displayLocation(item) }}
                </span>
              </a>

              <button
                v-if="holdingBadge(item)?.retry"
                type="button"
                class="holding-retry"
                @click="retryOnlineHolding(item)"
              >
                重试馆藏
              </button>

              <div v-if="card.mode === 'recommend'" class="book-feedback">
                <span
                  v-if="feedbackGiven[itemKey(card, item)] !== undefined"
                  :ref="(el) => setFeedbackRef(itemKey(card, item), el)"
                  class="feedback-done"
                  role="status"
                  tabindex="-1"
                >
                  <AppIcon name="check" :size="12" />
                  已记录 · {{ feedbackGiven[itemKey(card, item)] ? '感兴趣' : '不感兴趣' }}
                </span>
                <template v-else>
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
                    :title="feedbackEnabled ? '' : '回答完成后可反馈'"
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
                    :title="feedbackEnabled ? '' : '回答完成后可反馈'"
                    @click="submitFeedback(card, item, false)"
                  >
                    不感兴趣
                  </button>
                </template>
              </div>
            </div>
          </li>
        </TransitionGroup>
      </div>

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
  gap: 8px;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.book-group-label {
  color: var(--color-text-secondary);
}

.book-group-count {
  margin-left: auto;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-regular);
  opacity: 0.8;
}

.book-group-hint {
  margin: 2px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  line-height: 1.4;
}

/* 馆藏位置默认单列，完整展示复本；推荐/检索由 .book-list--carousel
   覆盖成一行横向书架。 */
.book-list {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 6px;
  margin: 0;
  padding: 8px 0 0;
  list-style: none;
}

.book-group--location .book-list {
  grid-template-columns: 1fr;
  gap: 0;
}

/* 推荐与检索是一行横向书架：一屏两张，触屏原生滑动、桌面鼠标拖动。
   滚动容器放在外层，内层 ul 只负责 flex 轨道。 */
.book-track {
  min-width: 0;
}

.book-track--carousel {
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scroll-snap-type: x mandatory;
  scroll-behavior: smooth;
  scrollbar-width: none;
  cursor: grab;
  -webkit-overflow-scrolling: touch;
}

.book-track--carousel.is-dragging {
  cursor: grabbing;
  scroll-snap-type: none;
  scroll-behavior: auto;
  user-select: none;
}

.book-list--carousel {
  display: flex;
  grid-template-columns: none;
  gap: 6px;
}

.book-list--carousel > .book-item {
  flex: 0 0 calc(50% - 3px);
  scroll-snap-align: start;
}

.book-track--carousel:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}

.book-track--carousel::-webkit-scrollbar {
  display: none;
}

.book-drag-hint {
  margin-left: 6px;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  font-weight: var(--weight-medium);
  white-space: nowrap;
  opacity: 0.8;
}

.book-carousel-nav {
  display: flex;
  gap: 4px;
  margin-left: 6px;
}

.book-scroll-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  cursor: pointer;
  transition:
    border-color var(--transition-fast),
    color var(--transition-fast);
}

/* 视觉保持 22px，命中区扩到 38px（对齐 ChatView .row-del 的做法）；
   按钮位于 .book-group-head 内，祖先链没有 overflow:hidden，不会被裁剪。 */
.book-scroll-btn::before {
  content: '';
  position: absolute;
  inset: -8px;
  border-radius: var(--radius-full);
}

.book-scroll-btn:hover {
  border-color: var(--color-primary-text);
  color: var(--color-primary-text);
}

.book-item {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 10px 12px;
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
}

/* 只有这段是「整块可点」的导航区；底部的反馈、重试与平面图是独立动作。 */
.book-link-area {
  display: flex;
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
  font-weight: var(--weight-medium);
  line-height: var(--leading-normal);
  transition: color var(--transition-fast);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

/* 推荐与检索的卡片内部固定成同一套行高：书名两行、作者一行、出版社一行、
   横线、索书号一行。这样横向卡片的横线与字段起点能对齐。 */
.book-group--recommend .book-head,
.book-group--search .book-head {
  min-height: 3em;
}

.book-group--recommend .book-item,
.book-group--search .book-item {
  min-height: 142px;
}

.book-group--recommend .book-meta,
.book-group--search .book-meta,
.book-group--recommend .book-publisher,
.book-group--search .book-publisher {
  min-height: 1.5em;
}

.book-head .badge {
  flex: 0 0 auto;
  margin-top: 1px;
}

/* 在线馆藏查询失败时在卡片内就地重试，不必跳详情页。 */
.holding-retry {
  flex: 0 0 auto;
  height: 24px;
  padding: 0 9px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  cursor: pointer;
}

.holding-retry:hover {
  border-color: var(--color-primary-text);
  background: var(--color-primary-light);
}

.book-meta {
  margin: 0;
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.book-publisher {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 0;
  overflow: hidden;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
  white-space: nowrap;
}

.book-publisher-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.book-field-label {
  flex: 0 0 3em;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  font-weight: var(--weight-medium);
}

.book-holdings {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 2px;
}

.holding-map-hint {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 4px;
  margin-top: 2px;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
}

.holding-map-hint:hover {
  color: var(--color-primary);
  text-decoration: underline;
}

.holding-map-hint:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}

.holding-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.holding-place {
  font-weight: var(--weight-medium);
}

.holding-call,
.holding-code {
  color: var(--color-text-muted);
}

.holding-more {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
}

/* 索书号与反馈共用卡片底部一行，空间不足时才让反馈换到下一行。 */
.book-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 1.8em;
  margin-top: 2px;
  padding-top: 8px;
  border-top: 1px solid var(--color-border-light);
}

.book-facts {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 6px;
  min-width: 110px;
  min-height: 24px;
  overflow: hidden;
  color: inherit;
  font-size: var(--text-2xs);
  line-height: 1.2;
  text-decoration: none;
  white-space: nowrap;
}

.book-facts:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}

.book-fact--call {
  min-width: 0;
  overflow: hidden;
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: var(--text-2xs);
  letter-spacing: 0.01em;
  text-overflow: ellipsis;
}

.book-location {
  min-width: 0;
  overflow: hidden;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  text-overflow: ellipsis;
}

/* 反馈固定在卡片底部操作行；与索书号同一行时靠右，宽度不足时自动换行。 */
.book-feedback {
  display: flex;
  flex: 0 0 auto;
  justify-content: flex-end;
  gap: 6px;
  min-height: 24px;
  margin-left: auto;
  padding: 0;
  border-top: 0;
}

.feedback-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 9px;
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
  border-color: var(--color-error-text);
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.feedback-btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.feedback-done {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 9px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.feedback-done svg {
  color: var(--color-primary-text);
}

.book-more {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  margin-top: 8px;
  padding: 8px 0 0;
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
  /* 180ms 字面量归一到最近的 --duration-normal（200ms，差 20ms）。 */
  transition: transform var(--duration-normal) ease;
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

/* leave 期间脱离文档流，否则收起时列表会先撑住再一次性跳动。 */
.book-item-leave-active {
  position: absolute;
  pointer-events: none;
}

@container (max-width: 360px) {
  .book-list {
    grid-template-columns: 1fr;
    gap: 6px;
  }

  .book-list--carousel > .book-item {
    flex-basis: 100%;
  }

  .book-drag-hint {
    display: none;
  }

  .book-group {
    padding: 10px;
  }

  .book-item {
    padding: 8px 10px;
  }
}
</style>
