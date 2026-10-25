<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useBookStore } from '../stores/books'
import * as booksApi from '../api/books'
import * as catalogApi from '../api/catalog'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import BaseModal from '../components/common/BaseModal.vue'
import CatalogHighlights from '../components/books/CatalogHighlights.vue'
import { readSearchQuery, hasSearchQuery, buildSearchQuery } from '../utils/bookSearchQuery'
import { isImeEnter } from '../utils/keyboard'

const store = useBookStore()
const route = useRoute()
const router = useRouter()

const query = ref('')
const field = ref('any')
const category = ref('')
const page = ref(1)
const jumpPage = ref(1)
const pageSize = 20
const ready = ref(false)
const searchNotice = ref('')
const searchInput = ref(null)
const highlights = ref(null)
const highlightsLoading = ref(false)
// 全馆总数由后端计数；分类求和会漏掉未分类的馆藏，两个页面因此显示不同数字。
const totalBooks = ref(null)

const isOnline = computed(() => store.isOnline)
const highlightGroups = computed(() => highlights.value?.groups || [])
const highlightsSyncedAt = computed(() => highlights.value?.latest_synced_at || '')
const highlightsStale = computed(() => Boolean(highlights.value?.stale))
const fieldOptions = computed(() => store.config?.search_fields || [])
const onlineNotice = computed(() => store.config?.notice || '检索结果来自图书馆 OPAC。')
const landingSubtitle = computed(() =>
  isOnline.value
    ? '实时查询图书馆 OPAC，支持书名、作者、ISBN 与索书号'
    : '支持书名、作者、ISBN 与索书号等进行检索',
)
const searchPlaceholder = computed(() =>
  isOnline.value ? '输入书名、作者、ISBN 或索书号' : '搜索书名、作者或 ISBN',
)

// 详情抽屉：检索动线不能止步于结果卡片 —— 详情里有索书号、记录号与完整架位。
// 先展示卡片上已有的数据再取详情，抽屉打开即有内容，不白屏等待。
const detailBook = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
let detailSeq = 0
const detailAvailability = computed(() => {
  const book = detailBook.value
  if (!isOnline.value || !book) return ''
  if (book.total_holdings) return `可借 ${book.available_holdings} / 共 ${book.total_holdings} 本`
  return '馆藏状态以 OPAC 为准'
})

async function openBookDetail(book) {
  const ticket = ++detailSeq
  detailBook.value = book
  detailError.value = ''
  detailLoading.value = true
  try {
    const data = isOnline.value
      ? await catalogApi.getCatalogBook(book.marc_no || book.id)
      : await booksApi.getBook(book.id)
    if (ticket !== detailSeq) return
    detailBook.value = data
  } catch (e) {
    if (ticket !== detailSeq) return
    detailError.value = extractErrorMessage(e, '加载图书详情失败')
  } finally {
    if (ticket === detailSeq) detailLoading.value = false
  }
}

function closeBookDetail() {
  detailSeq += 1
  detailBook.value = null
  detailLoading.value = false
  detailError.value = ''
}

/** 详情抽屉里的架位行：与卡片同一优先级（`shelf_address` 优先，见 store 注释）。 */
function detailShelf(book) {
  if (book.shelf_address) return book.shelf_address
  if (book.location) {
    const parts = [`${book.location.floor}F ${book.location.section}区 ${book.location.shelf}架`]
    if (book.location.description) parts.push(book.location.description)
    return parts.join(' · ')
  }
  return ''
}

function statusLabel(status) {
  const labels = { available: '可借', borrowed: '已借出', reserved: '已预约' }
  return labels[status] || '状态未知'
}

function statusBadge(status) {
  return status === 'available' ? 'badge-success' : status === 'borrowed' ? 'badge-error' : 'badge-warning'
}

/** 在线复本状态来自 OPAC 文本，只做展示分级，不改写原文。 */
function holdingBadge(status) {
  if (!status) return 'badge-warning'
  if (status.includes('可借')) return 'badge-success'
  if (status.includes('借')) return 'badge-error'
  return 'badge-warning'
}

/**
 * 「搜过了没有」由 URL 查询参数决定，不用本地布尔值。
 *
 * 用本地布尔值的话：刷新页面回到搜索首页（丢结果）、分享链接对方看到的是空页、
 * 浏览器「后退」退不出结果页。挂在 URL 上这三件事全都自然成立 ——
 * 而且「返回」就是真正的退回上一层，不需要自己伪造一个返回按钮。
 * 判断规则本身在 `utils/bookSearchQuery.js`（纯函数，可单测）。
 */
const searched = computed(() => hasSearchQuery(route.query))

const totalPages = computed(() => Math.max(1, Math.ceil(store.total / pageSize)))

/** 馆藏规模优先用后端全馆计数；接口失败时才退回分类求和。 */
const collectionSize = computed(() => {
  if (totalBooks.value != null) return totalBooks.value
  if (!store.categories.length) return null
  return store.categories.reduce((sum, item) => sum + (item.count || 0), 0)
})

/** 搜索首页的分类快捷入口：只取前若干个，避免摆成一堵墙。 */
const LANDING_CATEGORY_LIMIT = 10
const landingCategories = computed(() => store.categories.slice(0, LANDING_CATEGORY_LIMIT))

function applyQuery() {
  const next = readSearchQuery(route.query)
  query.value = next.q
  field.value = next.field
  category.value = next.category
  page.value = next.page
  jumpPage.value = next.page
}

function runSearch() {
  const q = query.value.trim()
  if (isOnline.value && !q) {
    // OPAC 没有“浏览全部”接口；空检索词不能发请求，也不能把上一次结果留在页面上。
    store.$patch({ results: [], total: 0, error: null })
    searchNotice.value = '请先输入关键词'
    return
  }
  searchNotice.value = ''
  store.search({
    q,
    field: field.value,
    category: isOnline.value ? '' : category.value,
    page: page.value,
    size: pageSize,
  })
}

async function loadHighlights() {
  highlightsLoading.value = true
  try {
    highlights.value = await catalogApi.getHighlights({ limit: 8 })
  } catch {
    // 热门区是补充内容，失败时不遮挡检索主流程。
    highlights.value = null
  } finally {
    highlightsLoading.value = false
  }
}

function stripBookTitle(title) {
  return String(title || '')
    .trim()
    .replace(/^《/, '')
    .replace(/》$/, '')
    .trim()
}

function selectHighlight({ item }) {
  if (!item) return
  if (item.marc_no && isOnline.value) {
    openBookDetail({ id: item.marc_no, marc_no: item.marc_no, title: item.title })
    return
  }
  if (item.marc_no) {
    // 本地模式没有在线记录号；用题名回到本地检索结果层。
    pushQuery({ q: stripBookTitle(item.title), field: 'any', browse: true })
    return
  }
  if (item.source_url) {
    window.open(item.source_url, '_blank', 'noopener')
  }
}

function searchHighlight(item) {
  const term = stripBookTitle(item?.title)
  if (!term) return
  query.value = term
  field.value = 'any'
  pushQuery({ q: term, field: 'any', browse: true })
}

onMounted(async () => {
  document.addEventListener('keydown', onGlobalKeydown)
  const configPromise = store.loadConfig()
  loadHighlights()
  await configPromise
  if (!isOnline.value) {
    // 分类取值来自后端：真实馆藏的 category 是中图法类目（`I 文学` 等），
    // 前端硬编码的英文分类只命中 22 册种子书，会让「关键词 + 分类」恒为 0 条。
    store.loadCategories()
    booksApi
      .getBookStats()
      .then((data) => {
        totalBooks.value = data.total_books
      })
      .catch(() => {
        // 统计失败不影响检索，退回分类求和。
      })
  }
  applyQuery()
  ready.value = true
  // 搜索首页不查数据。 一进页面就糊上一屏默认结果，用户会把它当成全部馆藏
  if (searched.value) runSearch()
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onGlobalKeydown)
})

// 搜索 / 翻页 / 点分类 / 浏览器前进后退 —— 全部收敛到这一条路径
watch(
  () => route.query,
  () => {
    if (!ready.value) return
    applyQuery()
    if (searched.value) runSearch()
  },
)

/** 统一在查询串里表达搜索条件；空条件退化成「浏览全部」。 */
function pushQuery(next) {
  router.push({ query: buildSearchQuery(next) })
}

function handleSearch() {
  const q = query.value.trim()
  if (isOnline.value && !q) {
    searchNotice.value = '请先输入关键词'
    return
  }
  searchNotice.value = ''
  pushQuery({
    q,
    field: field.value,
    category: isOnline.value ? '' : category.value,
    browse: true,
  })
}

/** 输入法选字时的 Enter 只上屏，不触发检索。 */
function onSearchEnter(event) {
  if (isImeEnter(event)) return
  handleSearch()
}

function clearQuery() {
  query.value = ''
  searchNotice.value = ''
  searchInput.value?.focus()
}

/** `/` 聚焦首页搜索框；在输入控件和弹窗内不抢快捷键。 */
function onGlobalKeydown(event) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return
  if (event.key !== '/') return
  if (searched.value || document.querySelector('[role="dialog"]')) return
  const target = event.target
  const tag = target?.tagName?.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return
  event.preventDefault()
  searchInput.value?.focus()
}

function pickCategory(c) {
  pushQuery({ category: c, browse: true })
}

function browseAll() {
  pushQuery({ browse: true })
}

function goPage(p) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  if (isOnline.value && !query.value.trim()) {
    searchNotice.value = '请先输入关键词'
    return
  }
  // 浏览全部时第 1 页没有 q/category；不传 browse 会让 URL 变空、退回搜索首页。
  pushQuery({
    q: query.value,
    field: field.value,
    category: isOnline.value ? '' : category.value,
    page: p,
    browse: true,
  })
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function backToLanding() {
  router.push({ query: {} })
}

function categoryLabel(c) {
  return c ? `${c}（${countOf(c)}）` : '全部分类'
}

watch(query, () => {
  searchNotice.value = ''
})

// 分享/书签里的页码可能已经超出结果范围；按 API 返回的总数收敛到最后一页，
// 否则页面会停在空白结果且分页按钮全部无效。
watch([() => store.loading, () => store.total], ([loading, total]) => {
  if (loading || !searched.value || store.error) return
  const maxPage = Math.max(1, Math.ceil(total / pageSize))
  if (page.value <= maxPage) return
  page.value = maxPage
  jumpPage.value = maxPage
  router.replace({
    query: buildSearchQuery({
      q: query.value,
      field: field.value,
      category: isOnline.value ? '' : category.value,
      page: maxPage,
      browse: true,
    }),
  })
})

function countOf(c) {
  return store.categories.find((item) => item.category === c)?.count ?? 0
}
</script>

<template>
  <!-- 第一层：搜索首页。不显示任何书目数据 —— 这里只负责把检索意图问清楚。 -->
  <div v-if="!searched" class="book-page landing">
    <section class="landing-hero">
      <div class="landing-head">
        <p class="landing-eyebrow">
          {{ isOnline ? '图书馆 OPAC · 实时目录' : '图书馆馆藏目录' }}
        </p>
        <h1 class="landing-title">馆藏检索</h1>
        <p class="landing-sub">{{ landingSubtitle }}</p>
        <p v-if="collectionSize && !isOnline" class="landing-sub landing-sub--count">
          当前馆藏数：{{ collectionSize.toLocaleString() }} 册
        </p>
        <p v-if="store.configError" class="muted small">{{ store.configError }}</p>
        <p v-if="!isOnline && store.categoriesError" class="muted small">分类暂时不可用，仍可按关键词检索</p>
      </div>

      <div class="landing-search" :class="{ 'has-field': isOnline }">
        <AppIcon name="search" :size="18" class="landing-search-icon" />
        <select v-if="isOnline" v-model="field" class="form-select landing-field" aria-label="检索字段">
          <option v-for="item in fieldOptions" :key="item.code" :value="item.code">
            {{ item.label }}
          </option>
        </select>
        <div class="landing-input-wrap">
          <input
            ref="searchInput"
            v-model="query"
            type="text"
            class="landing-input"
            :placeholder="searchPlaceholder"
            aria-label="检索馆藏"
            aria-keyshortcuts="/"
            @keydown.enter="onSearchEnter"
            @keydown.esc="clearQuery"
          />
          <button
            v-if="query"
            class="landing-clear"
            type="button"
            aria-label="清空检索词"
            title="清空"
            @click="clearQuery"
          >
            <AppIcon name="x" :size="14" />
          </button>
        </div>
        <button class="btn btn-primary landing-submit" @click="handleSearch">
          <AppIcon name="search" :size="15" />
          检索
        </button>
      </div>
      <p v-if="searchNotice" class="search-alert" role="alert">
        <AppIcon name="alert-circle" :size="14" />
        <span>{{ searchNotice }}</span>
      </p>
      <p v-if="isOnline" class="landing-note">{{ onlineNotice }}</p>
      <p class="landing-keyhint"><kbd>/</kbd> 快速定位检索框</p>
    </section>

    <CatalogHighlights
      v-if="highlightGroups.length || highlightsLoading"
      :groups="highlightGroups"
      :loading="highlightsLoading"
      :synced-at="highlightsSyncedAt"
      :stale="highlightsStale"
      @select="selectHighlight"
      @search="searchHighlight"
    />

    <div v-if="!isOnline && store.categories.length" class="landing-block">
      <p class="landing-block-title">按分类浏览</p>
      <div class="chip-row">
        <button
          v-for="c in landingCategories"
          :key="c.category"
          type="button"
          class="bs-chip"
          @click="pickCategory(c.category)"
        >
          {{ c.category }}
          <span class="chip-count">{{ c.count }}</span>
        </button>
      </div>
    </div>

    <div v-if="!isOnline" class="landing-block">
      <button type="button" class="btn btn-secondary" @click="browseAll">浏览全部馆藏</button>
    </div>
  </div>

  <!-- 第二层：检索结果 -->
  <div v-else class="book-page">
    <div class="result-bar">
      <button type="button" class="back-link" @click="backToLanding">
        <AppIcon name="arrow-left" :size="16" />
        <span>馆藏检索</span>
      </button>
    </div>

    <div class="search-bar">
      <select v-if="isOnline" v-model="field" class="form-select" style="width: auto" aria-label="检索字段">
        <option v-for="item in fieldOptions" :key="item.code" :value="item.code">
          {{ item.label }}
        </option>
      </select>
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        :placeholder="searchPlaceholder"
        :aria-label="searchPlaceholder"
        @keydown.enter="onSearchEnter"
      />
      <select
        v-if="!isOnline"
        v-model="category"
        class="form-select"
        style="width: auto"
        aria-label="按分类筛选"
      >
        <option value="">全部分类</option>
        <option v-for="c in store.categories" :key="c.category" :value="c.category">
          {{ categoryLabel(c.category) }}
        </option>
      </select>
      <button class="btn btn-primary" @click="handleSearch">检索</button>
    </div>
    <p v-if="searchNotice" class="search-alert" role="alert">
      <AppIcon name="alert-circle" :size="14" />
      <span>{{ searchNotice }}</span>
    </p>

    <div v-if="store.loading" class="status-msg">搜索中…</div>
    <div v-else-if="store.error" class="status-msg error">
      <span>{{ store.error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="runSearch">重试</button>
    </div>
    <div v-else-if="store.results.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="40" />
      <p>{{ isOnline && !query.trim() ? '请输入检索词开始检索' : '未找到相关图书，试试其他关键词' }}</p>
    </div>

    <div v-else>
      <div class="book-grid">
        <article
          v-for="book in store.results"
          :key="book.id || book.marc_no"
          class="book-card"
          role="button"
          tabindex="0"
          :aria-label="`查看《${book.title}》详情`"
          @click="openBookDetail(book)"
          @keydown.enter="openBookDetail(book)"
          @keydown.space.prevent="openBookDetail(book)"
        >
          <div class="card-top">
            <h3>{{ book.title }}</h3>
            <span v-if="isOnline && book.doc_type" class="badge badge-info">{{ book.doc_type }}</span>
            <span v-else-if="!isOnline" class="badge" :class="statusBadge(book.status)">
              {{ statusLabel(book.status) }}
            </span>
          </div>
          <div class="book-meta">
            <span v-if="book.author">{{ book.author }}</span>
            <span v-if="book.publisher">{{ book.publisher }}</span>
            <span v-if="isOnline && book.pub_year">出版年 {{ book.pub_year }}</span>
            <span v-if="book.isbn">ISBN {{ book.isbn }}</span>
          </div>
          <p v-if="book.description" class="book-desc">
            {{ book.description.slice(0, 150) }}{{ book.description.length > 150 ? '…' : '' }}
          </p>
          <!-- `shelf_address` 是后端 `format_location()` 的唯一输出，始终可用：
               有 Location 行的 22 册种子书显示「3F B区 B-12号书架」，其余 45 万册
               导入馆藏回退成「按索书号 I247.5/628.99 排架」。前端曾经只读
               `book.location`，而导入馆藏该字段为 null，于是整个真实馆藏都显示不出
               位置 —— 后端那条修复在 HTTP 层生效、在页面上等于没做。 -->
          <div v-if="!isOnline && (book.shelf_address || book.location)" class="book-location">
            <AppIcon name="map-pin" :size="14" />
            <span v-if="book.shelf_address">{{ book.shelf_address }}</span>
            <span v-else>
              {{ book.location.floor }}F {{ book.location.section }}区 {{ book.location.shelf }}架
            </span>
            <span v-if="book.location && book.location.description"> · {{ book.location.description }} </span>
          </div>
          <div v-if="isOnline && book.call_no" class="book-location">
            <AppIcon name="map-pin" :size="14" />
            <span>索书号 {{ book.call_no }}</span>
          </div>
          <div class="card-more">
            <span class="card-more-link">查看详情</span>
            <AppIcon name="arrow-left" :size="13" class="card-more-icon" />
          </div>
        </article>
      </div>

      <!-- 分页 -->
      <div v-if="totalPages > 1" class="pager">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span class="pager-info">{{ page }} / {{ totalPages }} (共 {{ store.total }} 条)</span>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="goPage(page + 1)">
          下一页
        </button>
        <label class="pager-jump">
          跳至
          <input
            v-model.number="jumpPage"
            type="number"
            min="1"
            :max="totalPages"
            @keyup.enter="goPage(jumpPage)"
          />
          页
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            :disabled="jumpPage === page"
            @click="goPage(jumpPage)"
          >
            跳转
          </button>
        </label>
      </div>
    </div>
  </div>

  <!-- 详情抽屉：贴右满高，展示卡片放不下的索书号、记录号与完整架位 -->
  <BaseModal v-if="detailBook" :title="detailBook.title" align="right" @close="closeBookDetail">
    <div class="detail-body">
      <p v-if="detailLoading" class="detail-status">正在载入详情…</p>
      <p v-if="detailError" class="detail-status error">
        {{ detailError }}
        <button class="btn btn-secondary btn-sm" @click="openBookDetail(detailBook)">重试</button>
      </p>

      <div class="detail-head">
        <!-- 抽屉头部已经渲染题名，正文不再重复一遍。 -->
        <span v-if="isOnline" class="badge badge-info">{{ detailAvailability }}</span>
        <span v-else class="badge" :class="statusBadge(detailBook.status)">
          {{ statusLabel(detailBook.status) }}
        </span>
      </div>

      <dl class="detail-list">
        <template v-if="detailBook.author"
          ><dt>作者</dt>
          <dd>{{ detailBook.author }}</dd></template
        >
        <template v-if="detailBook.publisher"
          ><dt>出版社</dt>
          <dd>{{ detailBook.publisher }}</dd></template
        >
        <template v-if="isOnline && detailBook.pub_year"
          ><dt>出版年</dt>
          <dd>{{ detailBook.pub_year }}</dd></template
        >
        <template v-if="detailBook.category"
          ><dt>{{ isOnline ? '分类号' : '分类' }}</dt>
          <dd>{{ detailBook.category }}</dd></template
        >
        <template v-if="isOnline && detailBook.doc_type"
          ><dt>文献类型</dt>
          <dd>{{ detailBook.doc_type }}</dd></template
        >
        <template v-if="detailBook.isbn"
          ><dt>ISBN</dt>
          <dd>{{ detailBook.isbn }}</dd></template
        >
        <template v-if="detailBook.call_no"
          ><dt>索书号</dt>
          <dd class="mono">{{ detailBook.call_no }}</dd></template
        >
        <template v-if="detailBook.marc_no"
          ><dt>书目记录号</dt>
          <dd class="mono">{{ detailBook.marc_no }}</dd></template
        >
        <template v-if="isOnline && detailBook.series"
          ><dt>丛编</dt>
          <dd>{{ detailBook.series }}</dd></template
        >
        <template v-if="isOnline && detailBook.physical"
          ><dt>载体形态</dt>
          <dd>{{ detailBook.physical }}</dd></template
        >
        <template v-if="isOnline && detailBook.subjects"
          ><dt>主题</dt>
          <dd>{{ detailBook.subjects }}</dd></template
        >
        <template v-if="(!isOnline || !detailBook.holdings?.length) && detailShelf(detailBook)"
          ><dt>架位</dt>
          <dd>{{ detailShelf(detailBook) }}</dd></template
        >
      </dl>

      <section v-if="isOnline && detailBook.holdings?.length" class="detail-holdings">
        <h4>馆藏复本</h4>
        <ul>
          <li v-for="(holding, index) in detailBook.holdings" :key="index">
            <div class="holding-main">
              <span class="holding-place">
                {{ holding.location || '馆藏地未知' }}
                <template v-if="holding.shelf"> · {{ holding.shelf }}</template>
              </span>
              <span class="badge" :class="holdingBadge(holding.status)">
                {{ holding.status || '状态未知' }}
              </span>
            </div>
            <div class="holding-meta">
              <span v-if="holding.call_no">索书号 {{ holding.call_no }}</span>
              <span v-if="holding.barcode">条码号 {{ holding.barcode }}</span>
            </div>
          </li>
        </ul>
      </section>
      <p v-else-if="isOnline && !detailLoading && !detailError" class="muted small">
        在线目录暂未返回馆藏复本信息。
      </p>

      <p v-if="detailBook.description" class="detail-desc">{{ detailBook.description }}</p>
      <a
        v-if="isOnline && detailBook.source_url"
        class="source-link"
        :href="detailBook.source_url"
        target="_blank"
        rel="noopener"
      >
        在 OPAC 查看原始记录
      </a>
    </div>
  </BaseModal>
</template>

<style scoped>
.book-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* 搜索首页 */
.landing {
  max-width: none;
  padding-top: var(--space-8);
  gap: var(--space-6);
}

.landing-hero {
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
  padding: var(--space-8) var(--space-6);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: linear-gradient(135deg, var(--color-primary-light), var(--color-surface) 62%);
  box-shadow: var(--shadow-sm);
}

.landing-head {
  max-width: 640px;
  margin: 0 auto var(--space-5);
  text-align: center;
}

.landing-eyebrow {
  margin: 0 0 var(--space-2);
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: 600;
  letter-spacing: 0.08em;
}

.landing-title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-3xl);
  font-weight: 700;
  line-height: 1.15;
}

.landing-sub {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

.landing-sub--count {
  margin-top: 2px;
  color: var(--color-text-muted);
}

/* 整条搜索框是一个圆角容器，输入框自己去掉边框 ——
   三个带边框的控件并排会显得零碎 */
.landing-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  max-width: 720px;
  margin: 0 auto;
  padding: var(--space-2);
  padding-left: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  box-shadow: var(--shadow-sm);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.landing-search:focus-within {
  border-color: var(--color-primary-text);
  box-shadow: 0 0 0 3px var(--color-primary-ring);
}

.search-alert {
  display: flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  max-width: 100%;
  margin: 0;
  padding: 6px 11px;
  border-radius: var(--radius-full);
  background: var(--color-error-bg);
  color: var(--color-error-text);
  font-size: var(--text-xs);
  font-weight: 500;
  line-height: 1.5;
}

.search-alert svg {
  flex-shrink: 0;
}

.landing-hero .search-alert {
  margin: var(--space-3) auto 0;
}

.landing-search-icon {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.landing-input-wrap {
  position: relative;
  display: flex;
  align-items: center;
  flex: 1;
  min-width: 0;
}

.landing-input {
  flex: 1;
  min-width: 0;
  padding: var(--space-2) 28px var(--space-2) 0;
  border: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--text-lg);
}

.landing-input:focus {
  outline: none;
}

.landing-clear {
  position: absolute;
  right: 0;
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: none;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
}

.landing-clear:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
}

.landing-clear:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 1px;
}

.landing-field {
  width: auto;
  min-width: 88px;
  padding: 6px 8px;
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.landing-submit {
  flex-shrink: 0;
  gap: 5px;
  min-height: 40px;
  padding-inline: 20px;
}

.landing-note {
  margin: var(--space-3) auto 0;
  max-width: 640px;
  text-align: center;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.6;
}

.landing-keyhint {
  margin: var(--space-2) 0 0;
  text-align: center;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.landing-keyhint kbd {
  display: inline-block;
  min-width: 18px;
  padding: 0 4px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
  font-family: var(--font-mono);
  line-height: 18px;
}

.landing-block {
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
}

.landing-block-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--color-text-muted);
  margin-bottom: var(--space-2);
}

.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

/* 分类快捷入口是「可点击的筛选片」（button + hover 变色 + 计数），
   与共享的静态圆片 `.chip`（style.css）形状不同，用本页自己的名字。 */
.bs-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: none;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.bs-chip:hover {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.chip-count {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.bs-chip:hover .chip-count {
  color: var(--color-primary-text);
}

/* 结果层 */
.result-bar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  margin-left: -8px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.back-link:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.search-bar {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.search-input {
  flex: 1;
  min-width: 200px;
}

.book-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: var(--space-3);
}

.book-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  transition: box-shadow var(--transition-fast);
  cursor: pointer;
}

.book-card:hover,
.book-card:focus-visible {
  box-shadow: var(--shadow-md);
}

.card-more {
  display: flex;
  align-items: center;
  gap: 4px;
  padding-top: var(--space-2);
  font-size: var(--text-sm);
  color: var(--color-primary-text);
}

.card-more-icon {
  transform: scaleX(-1);
}

/* 详情抽屉 */
.detail-body {
  padding: var(--space-6);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  overflow-y: auto;
}

.detail-status {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.detail-status.error {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  color: var(--color-error);
}

.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.detail-list {
  display: grid;
  grid-template-columns: 96px 1fr;
  gap: var(--space-2) var(--space-4);
  margin: 0;
  font-size: var(--text-sm);
}

.detail-list dt {
  color: var(--color-text-muted);
}

.detail-list dd {
  margin: 0;
  color: var(--color-text);
  overflow-wrap: anywhere;
}

.detail-list .mono {
  font-family: var(--font-mono);
}

.detail-desc {
  margin: 0;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.7;
  white-space: pre-line;
}

.detail-holdings {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
}

.detail-holdings h4 {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: 600;
}

.detail-holdings ul {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}

.detail-holdings li {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
}

.holding-main {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  font-size: var(--text-sm);
}

.holding-place {
  line-height: 1.5;
}

.holding-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  margin-top: 4px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.source-link {
  align-self: flex-start;
  color: var(--color-primary-text);
  font-size: var(--text-sm);
}

.card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.card-top h3 {
  font-size: var(--text-base);
  font-weight: 600;
  min-width: 0;
}

.card-top .badge {
  flex-shrink: 0;
  white-space: nowrap;
}

.book-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-bottom: var(--space-2);
}

.book-desc {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
  margin-bottom: var(--space-3);
}

.book-location {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-sm);
  color: var(--color-text);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
}

.pager {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-4) 0;
}
.pager-info {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.pager-jump {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.pager-jump input {
  width: 72px;
  padding: 4px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
}

@media (max-width: 767px) {
  .book-grid {
    grid-template-columns: 1fr;
  }
  .search-bar {
    flex-direction: column;
  }
  .search-bar .btn {
    width: 100%;
  }
  .landing {
    padding-top: var(--space-6);
    gap: var(--space-5);
  }
  .landing-hero {
    padding: var(--space-6) var(--space-5);
  }
}

@media (max-width: 560px) {
  .landing-hero {
    padding: var(--space-5) var(--space-4);
  }

  .landing-search {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      'input input'
      'field submit';
    padding: var(--space-2);
    border-radius: var(--radius-lg);
  }

  .landing-search:not(.has-field) {
    grid-template-areas:
      'input input'
      'submit submit';
  }

  .landing-search-icon {
    display: none;
  }

  .landing-field {
    grid-area: field;
    width: 100%;
  }

  .landing-input-wrap {
    grid-area: input;
  }

  .landing-submit {
    grid-area: submit;
    min-height: 38px;
    padding-inline: 16px;
  }

  .landing-search:not(.has-field) .landing-submit {
    width: 100%;
  }

  .landing-keyhint {
    display: none;
  }
}
</style>
