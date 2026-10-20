<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useBookStore } from '../stores/books'
import AppIcon from '../components/common/AppIcon.vue'
import { readSearchQuery, hasSearchQuery, buildSearchQuery } from '../utils/bookSearchQuery'

const store = useBookStore()
const route = useRoute()
const router = useRouter()

const query = ref('')
const category = ref('')
const page = ref(1)
const pageSize = 20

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

/** 馆藏规模 = 各分类册数之和；分类没加载出来时不显示，不编造数字。 */
const collectionSize = computed(() => {
  if (!store.categories.length) return null
  return store.categories.reduce((sum, item) => sum + (item.count || 0), 0)
})

/** 搜索首页的分类快捷入口：只取前若干个，避免摆成一堵墙。 */
const LANDING_CATEGORY_LIMIT = 10
const landingCategories = computed(() => store.categories.slice(0, LANDING_CATEGORY_LIMIT))

function applyQuery() {
  const next = readSearchQuery(route.query)
  query.value = next.q
  category.value = next.category
  page.value = next.page
}

function runSearch() {
  store.search({ q: query.value, category: category.value, page: page.value, size: pageSize })
}

onMounted(() => {
  // 分类取值来自后端：真实馆藏的 category 是中图法类目（`I 文学` 等），
  // 前端硬编码的英文分类只命中 22 册种子书，会让「关键词 + 分类」恒为 0 条。
  store.loadCategories()
  applyQuery()
  // 搜索首页不查数据。 一进页面就糊上一屏默认结果，用户会把它当成全部馆藏
  if (searched.value) runSearch()
})

// 搜索 / 翻页 / 点分类 / 浏览器前进后退 —— 全部收敛到这一条路径
watch(
  () => route.query,
  () => {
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
  pushQuery({ q, category: category.value, browse: true })
}

function pickCategory(c) {
  pushQuery({ category: c, browse: true })
}

function browseAll() {
  pushQuery({ browse: true })
}

function goPage(p) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  pushQuery({ q: query.value, category: category.value, page: p })
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function backToLanding() {
  router.push({ query: {} })
}

function categoryLabel(c) {
  return c ? `${c}（${countOf(c)}）` : '全部分类'
}

function countOf(c) {
  return store.categories.find((item) => item.category === c)?.count ?? 0
}
</script>

<template>
  <!-- 第一层：搜索首页。不显示任何书目数据 —— 这里只负责把检索意图问清楚。 -->
  <div v-if="!searched" class="book-page landing">
    <div class="landing-head">
      <h1 class="landing-title">馆藏检索</h1>
      <p class="landing-sub">
        支持书名、作者、ISBN 与索书号
        <template v-if="collectionSize"> · 当前馆藏约 {{ collectionSize.toLocaleString() }} 册</template>
      </p>
    </div>

    <div class="landing-search">
      <AppIcon name="search" :size="18" class="landing-search-icon" />
      <input
        v-model="query"
        type="text"
        class="landing-input"
        placeholder="输入书名、作者或 ISBN"
        aria-label="检索馆藏"
        @keydown.enter="handleSearch"
      />
      <button class="btn btn-primary" @click="handleSearch">搜索</button>
    </div>

    <div v-if="store.categories.length" class="landing-block">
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

    <div class="landing-block">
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
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        placeholder="搜索书名、作者或ISBN..."
        @keydown.enter="handleSearch"
      />
      <select v-model="category" class="form-select" style="width: auto">
        <option value="">全部分类</option>
        <option v-for="c in store.categories" :key="c.category" :value="c.category">
          {{ categoryLabel(c.category) }}
        </option>
      </select>
      <button class="btn btn-primary" @click="handleSearch">搜索</button>
    </div>

    <div v-if="store.loading" class="status-msg">搜索中...</div>
    <div v-else-if="store.error" class="status-msg error">
      <span>{{ store.error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="runSearch">重试</button>
    </div>
    <div v-else-if="store.results.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="40" />
      <p>未找到相关图书，试试其他关键词</p>
    </div>

    <div v-else>
      <div class="book-grid">
        <div v-for="book in store.results" :key="book.id" class="book-card">
          <div class="card-top">
            <h3>{{ book.title }}</h3>
            <span
              class="badge"
              :class="
                book.status === 'available'
                  ? 'badge-success'
                  : book.status === 'borrowed'
                    ? 'badge-error'
                    : 'badge-warning'
              "
            >
              {{ book.status === 'available' ? '可借' : book.status === 'borrowed' ? '已借出' : '已预约' }}
            </span>
          </div>
          <div class="book-meta">
            <span v-if="book.author">{{ book.author }}</span>
            <span v-if="book.publisher">{{ book.publisher }}</span>
            <span v-if="book.isbn">ISBN {{ book.isbn }}</span>
          </div>
          <p v-if="book.description" class="book-desc">
            {{ book.description.slice(0, 150) }}{{ book.description.length > 150 ? '...' : '' }}
          </p>
          <!-- `shelf_address` 是后端 `format_location()` 的唯一输出，始终可用：
               有 Location 行的 22 册种子书显示「3F B区 B-12号书架」，其余 45 万册
               导入馆藏回退成「按索书号 I247.5/628.99 排架」。前端曾经只读
               `book.location`，而导入馆藏该字段为 null，于是整个真实馆藏都显示不出
               位置 —— 后端那条修复在 HTTP 层生效、在页面上等于没做。 -->
          <div v-if="book.shelf_address || book.location" class="book-location">
            <AppIcon name="map-pin" :size="14" />
            <span v-if="book.shelf_address">{{ book.shelf_address }}</span>
            <span v-else>
              {{ book.location.floor }}F {{ book.location.section }}区 {{ book.location.shelf }}架
            </span>
            <span v-if="book.location && book.location.description"> · {{ book.location.description }} </span>
          </div>
        </div>
      </div>

      <!-- 分页 -->
      <div v-if="totalPages > 1" class="pager">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span class="pager-info">{{ page }} / {{ totalPages }} (共 {{ store.total }} 条)</span>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="goPage(page + 1)">
          下一页
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.book-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* 搜索首页 */
.landing {
  max-width: 640px;
  margin: 0 auto;
  padding-top: var(--space-12);
  gap: var(--space-8);
}

.landing-head {
  text-align: center;
}

.landing-title {
  font-size: var(--text-2xl);
  font-weight: 700;
  margin-bottom: var(--space-2);
}

.landing-sub {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

/* 整条搜索框是一个圆角容器，输入框自己去掉边框 ——
   三个带边框的控件并排会显得零碎 */
.landing-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  padding-left: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  transition:
    border-color var(--transition-fast),
    box-shadow var(--transition-fast);
}

.landing-search:focus-within {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--color-primary-ring);
}

.landing-search-icon {
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.landing-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--text-base);
  padding: var(--space-2) 0;
}

.landing-input:focus {
  outline: none;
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
  color: var(--color-primary);
}

.chip-count {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.bs-chip:hover .chip-count {
  color: var(--color-primary);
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
}

.book-card:hover {
  box-shadow: var(--shadow-md);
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
  }
}
</style>
