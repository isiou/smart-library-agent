<script setup>
/**
 * 官网阅读活动档案。
 *
 * 这里展示官网“阅读活动”各专题的文章目录，而不是排期活动：发布日期不是活动时间，
 * 所以不提供“即将开始/进行中”筛选，活动报名与时间以原文为准。
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import * as api from '../api/reading'
import AppIcon from '../components/common/AppIcon.vue'
import PagerBar from '../components/common/PagerBar.vue'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { formatDate, formatNumber } from '../utils/format'
import { isImeEnter } from '../utils/keyboard'
import { scrollBehavior } from '../utils/motion'
import { safeExternalUrl } from '../utils/url'

const PAGE_SIZE = 20
const enabled = ref(true)
const items = ref([])
const projects = ref([])
const total = ref(0)
const page = ref(1)
const { loading, error, run } = useAsyncGuard('无法读取阅读活动档案')
const project = ref('')
const query = ref('')
const appliedQuery = ref('')
const showAllProjects = ref(false)
const archiveRef = ref(null)

const allCount = computed(() => projects.value.reduce((sum, item) => sum + item.count, 0))
const activeProjectLabel = computed(
  () => projects.value.find((item) => item.key === project.value)?.label || '全部专题',
)

/** 专题书架只展示收录量最高的 6 个；其余收进“更多专题”，避免 20 项平铺压过正文。 */
const featuredProjects = computed(() =>
  [...projects.value]
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'zh-CN'))
    .slice(0, 6),
)
const remainingProjects = computed(() => {
  const featured = new Set(featuredProjects.value.map((item) => item.key))
  return projects.value.filter((item) => !featured.has(item.key))
})

/** 当前页文章按发布日期分组；跨页时同月标题可能重复，这是分页边界，不伪造汇总。 */
const monthGroups = computed(() => {
  const groups = []
  const byKey = new Map()
  for (const item of items.value) {
    const date = typeof item.published_at === 'string' ? item.published_at : ''
    const key = date.length >= 7 ? date.slice(0, 7) : 'undated'
    if (!byKey.has(key)) {
      const group = { key, label: monthLabel(key), items: [] }
      byKey.set(key, group)
      groups.push(group)
    }
    byKey.get(key).items.push(item)
  }
  return groups
})

function monthLabel(key) {
  if (key === 'undated') return '日期未注明'
  const [year, month] = key.split('-')
  return `${year}年${Number(month)}月`
}

function dayOf(value) {
  return typeof value === 'string' && value.length >= 10 ? value.slice(8, 10) : '—'
}

function monthShort(value) {
  return typeof value === 'string' && value.length >= 7 ? `${value.slice(0, 4)}.${value.slice(5, 7)}` : '—'
}

function scrollToArchive() {
  nextTick(() => {
    archiveRef.value?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
  })
}

async function load() {
  const requestKey = `${project.value}|${appliedQuery.value}|${page.value}`
  const data = await run(
    () =>
      api.listReadingActivities({
        project: project.value,
        q: appliedQuery.value,
        page: page.value,
        size: PAGE_SIZE,
      }),
    { latest: true, latestKey: 'reading-list' },
  )
  if (!data) {
    // 当前筛选失败时不要留下上一组结果，否则卡片会显示在新标题下面。
    if (requestKey === `${project.value}|${appliedQuery.value}|${page.value}`) {
      items.value = []
      total.value = 0
    }
    return
  }
  enabled.value = data.enabled !== false
  items.value = data.items || []
  projects.value = data.projects || []
  total.value = data.total || 0
}

function selectProject(key) {
  if (key === project.value) return
  project.value = key
  page.value = 1
  if (key && remainingProjects.value.some((item) => item.key === key)) {
    showAllProjects.value = true
  }
  load()
  scrollToArchive()
}

function changeProject(event) {
  selectProject(event.target.value)
}

function applyQuery() {
  appliedQuery.value = query.value.trim()
  page.value = 1
  load()
  scrollToArchive()
}

function onSearchEnter(event) {
  if (isImeEnter(event)) return
  applyQuery()
}

function resetFilters() {
  project.value = ''
  query.value = ''
  appliedQuery.value = ''
  page.value = 1
  showAllProjects.value = false
  load()
  scrollToArchive()
}

function guardExternalLink(event, url) {
  if (!safeExternalUrl(url)) event.preventDefault()
}

function goPage(next) {
  if (next === page.value) return
  page.value = next
  load()
  window.scrollTo({ top: 0, behavior: scrollBehavior() })
}

onMounted(load)
</script>

<template>
  <div class="reading-page">
    <header class="reading-head">
      <div class="head-copy">
        <p class="eyebrow">阅读推广 · 官网档案</p>
        <h1>阅读活动</h1>
        <p class="page-subtitle">浏览“在‘嘉’读书”等专题的往期文章</p>
        <p v-if="projects.length" class="head-stats">
          <span
            ><strong>{{ projects.length }}</strong> 个专题</span
          >
          <span class="head-stat-divider" aria-hidden="true"></span>
          <span
            ><strong>{{ formatNumber(allCount) }}</strong> 篇文章</span
          >
        </p>
      </div>
      <div class="head-actions">
        <router-link class="btn btn-secondary" to="/activities">
          <AppIcon name="calendar" :size="14" />
          活动中心
        </router-link>
      </div>
    </header>

    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
      <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
    </div>

    <div v-if="!enabled" class="empty-state">
      <AppIcon name="book-open" :size="38" />
      <p>当前环境未启用官网内容同步</p>
      <span class="muted small">在 ONLINE_DATA_MODE=on 时会显示图书馆官网的阅读活动档案。</span>
    </div>

    <div v-else class="reading-body">
      <section v-if="projects.length" class="shelf" aria-labelledby="shelf-title">
        <header class="section-head">
          <div>
            <p class="section-kicker">阅读推广专题</p>
            <h2 id="shelf-title">专题书架</h2>
          </div>
          <button
            class="shelf-all"
            :class="{ active: !project }"
            type="button"
            :aria-pressed="!project"
            @click="selectProject('')"
          >
            全部文章
            <span>{{ formatNumber(allCount) }}</span>
          </button>
        </header>

        <div class="shelf-grid">
          <button
            v-for="item in featuredProjects"
            :key="item.key"
            class="shelf-card"
            :class="{ active: project === item.key }"
            type="button"
            :aria-pressed="project === item.key"
            @click="selectProject(item.key)"
          >
            <span class="shelf-card-top">
              <span class="shelf-count">{{ item.count }}<small>篇</small></span>
              <AppIcon name="arrow-right" :size="15" />
            </span>
            <span class="shelf-name">{{ item.label }}</span>
            <span class="shelf-action">{{ project === item.key ? '当前专题' : '查看专题' }}</span>
          </button>
        </div>

        <div v-if="remainingProjects.length" class="shelf-more">
          <button
            class="shelf-more-toggle"
            type="button"
            aria-controls="shelf-index"
            :aria-expanded="showAllProjects"
            @click="showAllProjects = !showAllProjects"
          >
            <span>{{ showAllProjects ? '收起其余专题' : `更多专题（${remainingProjects.length}）` }}</span>
            <AppIcon name="plus" :size="14" :class="{ open: showAllProjects }" />
          </button>
          <div v-if="showAllProjects" id="shelf-index" class="shelf-index">
            <button
              v-for="item in remainingProjects"
              :key="item.key"
              class="shelf-index-item"
              :class="{ active: project === item.key }"
              type="button"
              :aria-pressed="project === item.key"
              @click="selectProject(item.key)"
            >
              <span>{{ item.label }}</span>
              <span>{{ item.count }}</span>
            </button>
          </div>
        </div>
      </section>

      <section ref="archiveRef" class="archive" aria-labelledby="archive-title">
        <header class="archive-head">
          <div>
            <p class="section-kicker">官网文章档案</p>
            <h2 id="archive-title">{{ activeProjectLabel }}</h2>
            <p>
              {{ appliedQuery ? `搜索“${appliedQuery}”` : '按发布时间归档；活动时间与报名以原文为准' }}
            </p>
          </div>
          <span class="archive-total">共 {{ formatNumber(total) }} 篇</span>
        </header>

        <div class="list-toolbar archive-toolbar">
          <select
            class="toolbar-select mobile-project-select"
            :value="project"
            aria-label="按阅读活动专题筛选"
            @change="changeProject"
          >
            <option value="">全部专题（{{ formatNumber(allCount) }}）</option>
            <option v-for="item in projects" :key="item.key" :value="item.key">
              {{ item.label }}（{{ formatNumber(item.count) }}）
            </option>
          </select>
          <label class="search-field">
            <AppIcon name="search" :size="15" />
            <input
              v-model="query"
              type="search"
              placeholder="搜索标题或摘要"
              aria-label="搜索阅读活动"
              @keydown.enter="onSearchEnter"
            />
          </label>
          <button class="btn btn-primary" type="button" @click="applyQuery">搜索</button>
          <button
            v-if="project || appliedQuery"
            class="btn btn-secondary"
            type="button"
            @click="resetFilters"
          >
            清除筛选
          </button>
        </div>

        <div v-if="loading" class="archive-skeleton" aria-hidden="true">
          <div v-for="n in 4" :key="n" class="skeleton-row">
            <span class="skeleton-date"></span>
            <span class="skeleton-lines">
              <span></span>
              <span></span>
              <span></span>
            </span>
          </div>
        </div>
        <div v-else-if="!items.length" class="empty-state archive-empty">
          <AppIcon name="calendar" :size="38" />
          <p>{{ appliedQuery ? '没有匹配的活动文章' : '暂无阅读活动档案' }}</p>
          <span class="muted small">试试其他关键词，或切换到全部专题。</span>
          <button
            v-if="project || appliedQuery"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="resetFilters"
          >
            清除筛选
          </button>
        </div>
        <template v-else>
          <div v-for="group in monthGroups" :key="group.key" class="month-group">
            <div class="month-head">
              <h3>{{ group.label }}</h3>
              <span>{{ group.items.length }} 篇</span>
            </div>
            <a
              v-for="item in group.items"
              :key="item.id"
              class="archive-row"
              :href="safeExternalUrl(item.source_url)"
              target="_blank"
              rel="noopener noreferrer"
              @click="guardExternalLink($event, item.source_url)"
            >
              <time class="archive-date" :datetime="item.published_at || undefined">
                <strong>{{ dayOf(item.published_at) }}</strong>
                <span>{{ monthShort(item.published_at) }}</span>
              </time>
              <div class="archive-copy">
                <div class="archive-meta">
                  <span class="archive-project">{{ item.project_label }}</span>
                  <span class="archive-source">
                    <AppIcon :name="item.is_external ? 'external-link' : 'book-open'" :size="12" />
                    {{ item.is_external ? '微信公众号' : '图书馆官网' }}
                  </span>
                </div>
                <h3>{{ item.title }}</h3>
                <p v-if="item.summary">{{ item.summary }}</p>
              </div>
              <span class="archive-open" aria-hidden="true">
                <AppIcon name="external-link" :size="15" />
              </span>
            </a>
          </div>
          <PagerBar
            v-if="total > PAGE_SIZE"
            :page="page"
            :total="total"
            :page-size="PAGE_SIZE"
            @change="goPage"
          />
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.reading-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}

.reading-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-4);
}

.head-copy {
  min-width: 0;
  max-width: 760px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.reading-head h1 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-xl);
}

.head-stats {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: var(--space-2) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.head-stats strong {
  color: var(--color-text);
  font-size: var(--text-lg);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.head-stat-divider {
  width: 1px;
  height: 12px;
  background: var(--color-border);
}

.reading-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

.section-head,
.archive-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.section-kicker {
  margin: 0 0 2px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
}

.section-head h2,
.archive-head h2 {
  margin: 0;
  font-size: var(--text-lg);
  line-height: 1.4;
}

.shelf-all {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 5px 10px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.shelf-all span {
  font-variant-numeric: tabular-nums;
}

.shelf-all:hover,
.shelf-all.active {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

.shelf-all.active {
  font-weight: 600;
}

.shelf-all:focus-visible,
.shelf-card:focus-visible,
.shelf-more-toggle:focus-visible,
.shelf-index-item:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.shelf-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin-top: var(--space-3);
}

.shelf-card {
  display: flex;
  flex-direction: column;
  min-height: 146px;
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  color: inherit;
  text-align: left;
  cursor: pointer;
  transition:
    transform var(--transition-fast),
    border-color var(--transition-fast),
    box-shadow var(--transition-fast),
    background var(--transition-fast);
}

.shelf-card:hover {
  transform: translateY(-2px);
  border-color: var(--color-primary-text);
  box-shadow: var(--shadow-md);
}

.shelf-card.active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
  box-shadow: inset 0 0 0 1px var(--color-primary-ring);
}

.shelf-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  color: var(--color-text-muted);
}

.shelf-count {
  color: var(--color-text);
  font-size: var(--text-xl);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}

.shelf-count small {
  margin-left: 4px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 500;
}

.shelf-card.active .shelf-count,
.shelf-card.active .shelf-action {
  color: var(--color-primary-text);
}

.shelf-name {
  margin-top: auto;
  padding-top: var(--space-4);
  font-size: var(--text-base);
  font-weight: 600;
  line-height: 1.45;
}

.shelf-action {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.shelf-card.active .shelf-action {
  font-weight: 600;
}

.shelf-more {
  margin-top: var(--space-2);
}

.shelf-more-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 0;
  border: 0;
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.shelf-more-toggle:hover {
  color: var(--color-primary-text);
}

.shelf-more-toggle svg {
  transition: transform var(--transition-fast);
}

.shelf-more-toggle svg.open {
  transform: rotate(45deg);
}

.shelf-index {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 2px;
  margin-top: var(--space-2);
  padding: var(--space-2);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.shelf-index-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  min-width: 0;
  padding: 7px 9px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  text-align: left;
  cursor: pointer;
}

.shelf-index-item span:first-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.shelf-index-item span:last-child {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-variant-numeric: tabular-nums;
}

.shelf-index-item:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.shelf-index-item.active {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-weight: 600;
}

.archive {
  scroll-margin-top: calc(var(--navbar-height) + var(--space-4));
  padding: var(--space-5);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.archive-head p:not(.section-kicker) {
  margin: 4px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.archive-total {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.archive-toolbar {
  margin-top: var(--space-4);
}

.mobile-project-select {
  display: none;
}

.archive-skeleton {
  display: flex;
  flex-direction: column;
  margin-top: var(--space-4);
}

.skeleton-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: var(--space-4);
  padding: 18px 0;
  border-bottom: 1px solid var(--color-border-light);
}

.skeleton-date,
.skeleton-lines span {
  display: block;
  border-radius: var(--radius-sm);
  background: var(--color-bg-subtle);
  animation: skeleton-pulse 1.4s ease-in-out infinite;
}

.skeleton-date {
  width: 42px;
  height: 46px;
}

.skeleton-lines {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 3px;
}

.skeleton-lines span:nth-child(1) {
  width: 28%;
  height: 11px;
}

.skeleton-lines span:nth-child(2) {
  width: 80%;
  height: 15px;
}

.skeleton-lines span:nth-child(3) {
  width: 58%;
  height: 12px;
}

@keyframes skeleton-pulse {
  0%,
  100% {
    opacity: 0.55;
  }

  50% {
    opacity: 1;
  }
}

.month-group {
  margin-top: var(--space-5);
}

.month-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-border);
}

.month-head h3 {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: 600;
}

.month-head span {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.archive-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr) 30px;
  gap: var(--space-4);
  align-items: start;
  margin: 0 calc(-1 * var(--space-2));
  padding: 16px var(--space-2);
  border-bottom: 1px solid var(--color-border-light);
  color: inherit;
  text-decoration: none;
  transition: background var(--transition-fast);
}

.archive-row:hover {
  background: var(--color-bg-subtle);
}

.archive-row:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.month-group:last-of-type .archive-row:last-child {
  border-bottom: 0;
}

.archive-date {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 2px;
  font-variant-numeric: tabular-nums;
}

.archive-date strong {
  color: var(--color-text);
  font-size: var(--text-xl);
  font-weight: 600;
  line-height: 1;
}

.archive-date span {
  color: var(--color-text-muted);
  font-size: 10px;
  letter-spacing: 0.02em;
}

.archive-copy {
  min-width: 0;
}

.archive-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: 5px;
}

.archive-project {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--color-info-bg);
  color: var(--color-info);
  font-size: var(--text-xs);
  font-weight: 500;
}

.archive-source {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.archive-copy h3 {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  line-height: 1.5;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.archive-copy p {
  display: -webkit-box;
  overflow: hidden;
  margin: 4px 0 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.archive-row:hover .archive-copy h3 {
  color: var(--color-primary-text);
}

.archive-open {
  display: inline-flex;
  justify-content: flex-end;
  padding-top: 18px;
  color: var(--color-text-muted);
  transition:
    color var(--transition-fast),
    transform var(--transition-fast);
}

.archive-row:hover .archive-open {
  color: var(--color-primary-text);
  transform: translateX(2px);
}

.archive-empty {
  margin-top: var(--space-4);
}

@media (max-width: 1023px) {
  .shelf-grid,
  .shelf-index {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .mobile-project-select {
    display: block;
    flex: 1 1 180px;
  }
}

@media (max-width: 767px) {
  .reading-head {
    align-items: flex-start;
  }

  .head-copy {
    width: 100%;
    max-width: none;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1;
  }

  .archive {
    padding: var(--space-4);
  }

  .archive-row {
    grid-template-columns: minmax(0, 1fr) 24px;
    gap: var(--space-2);
    padding: 14px var(--space-2);
  }

  .archive-date {
    grid-column: 1 / -1;
    flex-direction: row;
    align-items: baseline;
    gap: 6px;
    padding-top: 0;
  }

  .archive-date strong {
    font-size: var(--text-base);
  }

  .archive-date span {
    font-size: var(--text-xs);
  }

  .archive-copy {
    grid-column: 1 / 2;
  }

  .archive-open {
    grid-column: 2 / 3;
    grid-row: 2;
    padding-top: 4px;
  }

  .archive-copy p {
    -webkit-line-clamp: 3;
  }

  .shelf-card {
    min-height: 132px;
  }
}

@media (max-width: 480px) {
  .shelf-grid,
  .shelf-index {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 560px) {
  .archive-toolbar {
    align-items: stretch;
  }

  .archive-toolbar .search-field {
    flex: 1 1 100%;
  }

  .archive-toolbar .btn {
    flex: 1 1 auto;
  }

  .head-stats {
    gap: 6px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .shelf-card,
  .shelf-more-toggle svg,
  .archive-row,
  .archive-open {
    transition: none;
  }

  .shelf-card:hover {
    transform: none;
  }

  .skeleton-date,
  .skeleton-lines span {
    animation: none;
  }
}
</style>
