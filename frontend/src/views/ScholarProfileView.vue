<script setup>
/**
 * 学人档案页。
 *
 * 特藏展厅的延伸页面，不套应用侧栏：与 `/special`、线上展览共用同一套
 * 暖纸底色、深色门厅与衬线标题。档案里的论文、关系与同机构学人都来自
 * 开放数据导入，`content` 每行就是一篇论文，由后端确定性解析。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { extractErrorMessage } from '../api/client'
import { useRoute, useRouter } from 'vue-router'

import * as api from '../api/specialCollection'
import AppIcon from '../components/common/AppIcon.vue'
import { getToken } from '../utils/session'
import { evidenceOf } from '../utils/tripleEvidence.js'
import { safeExternalUrl } from '../utils/url'

const route = useRoute()
const router = useRouter()

// 游客登录入口只读「有没有会话」。本页的 SSR 渲染守卫用例（verify_components_render）
// 只装路由、不装 Pinia，这里取 auth store 会让整页渲染失败；utils/session.js 是
// 会话存储的唯一入口，判定与 auth store 的 isAuthenticated 同源（!!token）。
// 登录走 /chat?login=1 并按 redirect 回跳，回本页时组件重新挂载、重新读取。
const hasSession = Boolean(getToken())

const profile = ref(null)
const loading = ref(false)
const error = ref('')

const paperQuery = ref('')
const yearFilter = ref('')
const visiblePapers = ref(30)
const showAllRelations = ref(false)

let loadSeq = 0

async function load(id) {
  if (!id) return
  const ticket = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const data = await api.getScholarProfile(id)
    if (ticket !== loadSeq) return
    profile.value = data
    visiblePapers.value = 30
    paperQuery.value = ''
    yearFilter.value = ''
    showAllRelations.value = false
    // 同机构学人可能在页面底部点击；换人后必须回到档案开头。
    if (typeof window !== 'undefined') window.scrollTo({ top: 0 })
  } catch (e) {
    if (ticket === loadSeq) {
      error.value = extractErrorMessage(e, '加载档案失败')
      profile.value = null
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

onMounted(() => load(route.params.id))
watch(() => route.params.id, load)

const sourceUrl = computed(() => safeExternalUrl(profile.value?.source_url))

/** 论文很多，本地筛选即可 —— 一位学者最多几百篇，不值得再打一次端点。 */
const filteredPapers = computed(() => {
  const papers = profile.value?.papers || []
  const q = paperQuery.value.trim().toLowerCase()
  const year = yearFilter.value
  return papers.filter((paper) => {
    if (year && paper.year !== year) return false
    if (!q) return true
    return paper.title.toLowerCase().includes(q) || (paper.venue || '').toLowerCase().includes(q)
  })
})

const shownPapers = computed(() => filteredPapers.value.slice(0, visiblePapers.value))

/** 年份分布画成小柱状图 —— 一眼看出这位学者的活跃期。 */
const yearBars = computed(() => {
  const dist = profile.value?.year_distribution || []
  const sorted = [...dist].sort((a, b) => String(a.name).localeCompare(String(b.name)))
  const max = Math.max(...sorted.map((d) => d.count), 1)
  return sorted.map((d) => ({ ...d, height: Math.max((d.count / max) * 100, 4) }))
})

const VISIBLE_RELATIONS = 10

/** 同一谓词合并成一组：一份档案里往往有十几条「发表」，平铺后很难扫。 */
const visibleRelations = computed(() => {
  const rows = profile.value?.relations || []
  return rows.slice(0, showAllRelations.value ? rows.length : VISIBLE_RELATIONS)
})

const groupedRelations = computed(() => {
  const groups = new Map()
  for (const relation of visibleRelations.value) {
    const predicate = relation.predicate || '关联'
    if (!groups.has(predicate)) groups.set(predicate, [])
    groups.get(predicate).push(relation)
  }
  return Array.from(groups, ([predicate, rows]) => ({ predicate, rows }))
})

function pickYear(year) {
  yearFilter.value = yearFilter.value === year ? '' : year
  visiblePapers.value = 30
}

function openScholar(itemId) {
  router.push({ name: 'scholar-profile', params: { id: itemId } })
}

/**
 * 返回上一页：从展览、展厅抽屉或上一位学人进入时回到来源语境，
 * 而不是固定落到特藏首页；直链/刷新进入（无历史）才退回特藏展厅。
 */
function goBack() {
  if (typeof window !== 'undefined' && window.history.state?.back) {
    router.back()
    return
  }
  router.push({ name: 'special', query: { tab: 'items' } })
}

function backToLibrary() {
  router.push({ name: 'chat' })
}

/** 游客的登录入口：沿用 `/chat?login=1` 拉起登录框的既有路径，登录成功按 redirect 回本页。 */
function goLogin() {
  router.push({ name: 'chat', query: { login: '1', redirect: route.fullPath } })
}

/** 回到展厅里看这条档案的著录信息与关系依据。 */
function openItem() {
  const id = profile.value?.item_id || Number(route.params.id)
  if (id) router.push({ name: 'special', query: { tab: 'items', item: String(id) } })
}

function openGraph(name, mode = 'subject') {
  const value = String(name || '').trim()
  if (value) router.push({ name: 'special', query: { tab: 'graph', [mode]: value } })
}
</script>

<template>
  <div class="scholar-page">
    <header class="sch-top">
      <button class="btn btn-secondary btn-sm" type="button" @click="goBack">
        <AppIcon name="arrow-left" :size="13" /> 返回
      </button>
      <div class="sch-top-actions">
        <button class="sch-top-link" type="button" @click="openItem">在展厅中查看</button>
        <button class="sch-top-link" type="button" @click="backToLibrary">返回图书馆</button>
        <!-- 独立展厅没有应用顶栏，游客的登录入口放在页头行；沿用本页页头链接样式，不用蓝色 CTA。 -->
        <button v-if="!hasSession" class="sch-top-link" type="button" @click="goLogin">登录</button>
      </div>
    </header>

    <p v-if="error" class="sch-error" role="alert">
      {{ error }}
      <button class="sch-error-link" type="button" @click="load(route.params.id)">重试</button>
      <button class="sch-error-link" type="button" @click="openItem">在特藏展厅中查看该条目</button>
    </p>
    <p v-else-if="loading" class="sch-loading">正在载入学人档案…</p>

    <template v-else-if="profile">
      <section class="sch-hero">
        <div class="sch-hero-inner">
          <p class="sch-kicker">特藏数字人文 · 红树学人档案</p>
          <h1>{{ profile.title }}</h1>
          <p v-if="profile.description" class="sch-statement">{{ profile.description }}</p>
          <p class="sch-meta">
            <span>{{ profile.paper_count }} 篇论文</span>
            <span v-if="profile.year_min">{{ profile.year_min }}–{{ profile.year_max }}</span>
            <span v-for="org in profile.orgs" :key="org.name">{{ org.name }}</span>
          </p>
        </div>
      </section>

      <div class="sch-body">
        <section v-if="yearBars.length" class="sch-panel sch-years">
          <header class="sch-panel-head">
            <div>
              <h2>发表年份分布</h2>
              <p class="sch-hint">点击年份可筛选下方论文</p>
            </div>
            <span class="sch-total">{{ profile.paper_count }} 篇</span>
          </header>
          <div class="year-chart" role="group" aria-label="按发表年份筛选论文">
            <button
              v-for="bar in yearBars"
              :key="bar.name"
              class="year-bar"
              :class="{ active: yearFilter === bar.name }"
              :aria-pressed="yearFilter === bar.name"
              :title="`${bar.name} 年 ${bar.count} 篇`"
              type="button"
              @click="pickYear(bar.name)"
            >
              <span class="bar-count">{{ bar.count }}</span>
              <span class="bar-fill" :style="{ height: `${bar.height}%` }"></span>
              <span class="bar-label">{{ bar.name }}</span>
            </button>
          </div>
          <p v-if="yearFilter" class="sch-filter-note">
            已筛选 {{ yearFilter }} 年 ·
            <button class="link-btn" type="button" @click="pickYear(yearFilter)">清除</button>
          </p>
        </section>

        <div class="sch-columns">
          <section class="sch-panel sch-papers">
            <header class="sch-panel-head">
              <div>
                <h2>论文列表</h2>
                <p class="sch-hint">
                  共 {{ filteredPapers.length }} 篇<template v-if="yearFilter">
                    · {{ yearFilter }} 年</template
                  >
                </p>
              </div>
              <input
                v-model="paperQuery"
                class="sch-search"
                type="search"
                aria-label="在论文题名与期刊中筛选"
                placeholder="在论文题名与期刊中筛选"
              />
            </header>

            <p v-if="!filteredPapers.length" class="sch-empty">没有符合条件的论文</p>
            <ol v-else class="paper-list">
              <li v-for="(paper, i) in shownPapers" :key="`${paper.title}-${i}`">
                <span class="paper-index">{{ String(i + 1).padStart(3, '0') }}</span>
                <div class="paper-copy">
                  <p class="paper-title">{{ paper.title }}</p>
                  <p class="paper-meta">
                    <span v-if="paper.venue">{{ paper.venue }}</span>
                    <button v-if="paper.year" class="paper-year" type="button" @click="pickYear(paper.year)">
                      {{ paper.year }}
                    </button>
                  </p>
                </div>
              </li>
            </ol>

            <button
              v-if="filteredPapers.length > visiblePapers"
              class="btn btn-secondary btn-sm"
              type="button"
              @click="visiblePapers += 30"
            >
              加载更多（剩余 {{ filteredPapers.length - visiblePapers }} 篇）
            </button>
          </section>

          <aside class="sch-side">
            <section v-if="profile.venues.length" class="sch-panel">
              <h2 class="sch-side-title">主要期刊</h2>
              <ul class="sch-counts">
                <li v-for="venue in profile.venues" :key="venue.name">
                  <button type="button" @click="openGraph(venue.name)">{{ venue.name }}</button>
                  <b>{{ venue.count }}</b>
                </li>
              </ul>
            </section>

            <section v-if="profile.orgs.length" class="sch-panel">
              <h2 class="sch-side-title">任职机构</h2>
              <ul class="sch-counts">
                <li v-for="org in profile.orgs" :key="org.name">
                  <button type="button" @click="openGraph(org.name)">{{ org.name }}</button>
                  <b>{{ org.count }}</b>
                </li>
              </ul>
            </section>

            <section v-if="profile.peers.length" class="sch-panel">
              <header class="sch-side-head">
                <h2 class="sch-side-title">同机构学人</h2>
                <span>{{ profile.peers.length }}</span>
              </header>
              <p class="sch-hint">与这位学者任职于同一机构的其他学人</p>
              <button
                v-for="peer in profile.peers"
                :key="peer.item_id"
                class="sch-peer"
                type="button"
                @click="openScholar(peer.item_id)"
              >
                <span>{{ peer.name }}</span>
                <em>{{ peer.shared_orgs }} 个共同机构</em>
              </button>
            </section>

            <section class="sch-panel">
              <h2 class="sch-side-title">关系与原文摘录</h2>
              <p v-if="!profile.relations.length" class="sch-empty">暂无关系记录</p>
              <template v-else>
                <div v-for="group in groupedRelations" :key="group.predicate" class="sch-rel-group">
                  <p class="sch-rel-predicate">
                    {{ group.predicate }}<em>{{ group.rows.length }}</em>
                  </p>
                  <ul class="sch-relations">
                    <li v-for="(relation, i) in group.rows" :key="`${group.predicate}-${i}`">
                      <span class="sch-rel-head">
                        <button type="button" @click="openGraph(relation.subject)">
                          {{ relation.subject }}
                        </button>
                        <span>→</span>
                        <button type="button" @click="openGraph(relation.object)">
                          {{ relation.object }}
                        </button>
                      </span>
                      <span v-if="evidenceOf(relation)" class="sch-evidence">
                        原文：{{ evidenceOf(relation) }}
                      </span>
                    </li>
                  </ul>
                </div>
                <button
                  v-if="profile.relations.length > VISIBLE_RELATIONS"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="showAllRelations = !showAllRelations"
                >
                  {{
                    showAllRelations
                      ? '收起关系'
                      : `展开其余 ${profile.relations.length - VISIBLE_RELATIONS} 条`
                  }}
                </button>
              </template>
            </section>

            <section v-if="sourceUrl" class="sch-panel">
              <h2 class="sch-side-title">来源</h2>
              <a class="sch-source" :href="sourceUrl" target="_blank" rel="noopener noreferrer">
                <span>{{ profile.source_url }}</span>
                <em>打开原文 ↗</em>
              </a>
            </section>
          </aside>
        </div>
      </div>

      <footer class="sch-footer">
        <button class="btn btn-secondary btn-sm" type="button" @click="goBack">
          <AppIcon name="arrow-left" :size="13" /> 返回
        </button>
        <div class="sch-footer-actions">
          <button class="sch-top-link" type="button" @click="openItem">在展厅中查看条目</button>
          <button class="sch-top-link" type="button" @click="backToLibrary">返回图书馆</button>
        </div>
      </footer>
    </template>
  </div>
</template>

<style scoped>
.scholar-page {
  /* dh 色板正典在 style.css（亮暗两套），本页直接使用。 */
  min-height: 100vh;
  padding: var(--space-6) var(--space-9) var(--space-12);
  color: var(--dh-ink);
  background: radial-gradient(circle at 12% 0%, var(--dh-gold-veil), transparent 34%), var(--dh-paper);
}

.sch-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  max-width: 1160px;
  margin: 0 auto var(--space-4);
}

.sch-top-actions {
  display: flex;
  align-items: center;
  gap: var(--space-4);
}

.sch-top-link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-ink-soft);
  font: inherit;
  font-size: var(--text-xs);
  cursor: pointer;
}

.sch-top-link:hover {
  color: var(--dh-accent);
}

.sch-hero {
  position: relative;
  max-width: 1160px;
  margin: 0 auto 26px;
  overflow: hidden;
  color: var(--dh-text-warm);
  background:
    /* 有意保留，不随主题：门厅朱砂辉光是冻结装饰色，与 --dh-accent-glow 同基色，
       但档位是 30%（令牌为 32%）；从随主题变化的 --dh-accent-soft 派生会改变暗色渲染。 */
    radial-gradient(circle at 88% 10%, rgb(181 72 58 / 30%), transparent 44%),
    linear-gradient(120deg, var(--dh-hero), var(--dh-hero-2));
  border: 1px solid var(--dh-text-warm-10);
  border-radius: var(--dh-radius);
  /* 有意保留，不随主题：DH 深底与暖纸上的层次阴影是装饰的一部分。 */
  box-shadow: 0 20px 46px -34px rgb(0 0 0 / 70%);
}

.sch-hero::before {
  content: '';
  position: absolute;
  inset: 12px;
  border: 1px solid color-mix(in srgb, var(--dh-text-warm) 16%, transparent);
  pointer-events: none;
}

.sch-hero-inner {
  position: relative;
  z-index: 1;
  max-width: 860px;
  padding: var(--space-12) var(--space-12) 42px;
}

.sch-kicker {
  margin: 0 0 14px;
  color: var(--dh-border-warm);
  font-size: var(--text-xs);
  letter-spacing: 0.16em;
}

.sch-hero h1 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(2rem, 3.8vw, 3rem);
  font-weight: var(--weight-medium);
  line-height: 1.2;
  letter-spacing: 0.04em;
  color: var(--dh-text-warm-light);
}

.sch-statement {
  max-width: 72ch;
  margin: 18px 0 0;
  color: color-mix(in srgb, var(--dh-text-warm) 78%, transparent);
  font-size: var(--text-sm);
  line-height: 1.9;
}

.sch-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) 18px;
  margin: var(--space-5) 0 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--dh-text-warm-18);
  color: var(--dh-text-warm-62);
  font-size: var(--text-xs);
}

.sch-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
  max-width: 1160px;
  margin: 0 auto;
}

.sch-panel {
  padding: var(--space-5) 22px;
  background: var(--dh-surface);
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  /* 有意保留，不随主题：DH 深底与暖纸上的层次阴影是装饰的一部分。 */
  box-shadow: 0 18px 40px -36px rgb(36 31 25 / 50%);
}

.sch-panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
  margin-bottom: var(--space-4);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--dh-line);
}

.sch-panel h2 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 1.2rem;
  font-weight: var(--weight-semibold);
  letter-spacing: 0.04em;
}

.sch-hint {
  margin: var(--space-1) 0 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  line-height: var(--leading-body);
}

.sch-total {
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.sch-years .year-chart {
  display: flex;
  align-items: flex-end;
  gap: 5px;
  height: 118px;
  overflow-x: auto;
  padding-bottom: 2px;
}

.year-bar {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  gap: 3px;
  min-width: 34px;
  height: 100%;
  padding: 0;
  border: 0;
  background: none;
  cursor: pointer;
}

.bar-count {
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  font-variant-numeric: tabular-nums;
}

.bar-fill {
  width: 16px;
  background: var(--dh-accent);
  opacity: 0.62;
  border-radius: var(--dh-radius-sm) var(--dh-radius-sm) 0 0;
  transition:
    opacity 0.16s ease,
    background 0.16s ease;
}

.year-bar:hover .bar-fill,
.year-bar.active .bar-fill {
  opacity: 1;
}

.year-bar.active .bar-label {
  color: var(--dh-accent);
  font-weight: var(--weight-semibold);
}

.bar-label {
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  font-variant-numeric: tabular-nums;
}

.sch-filter-note {
  margin: 10px 0 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}

.sch-columns {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 18px;
  align-items: start;
}

.sch-side {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.sch-side-title {
  margin: 0 0 10px;
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
}

.sch-side-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.sch-side-head span {
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
}

.sch-search {
  flex: 1;
  min-width: 220px;
  max-width: 340px;
  padding: var(--space-2) 10px;
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius-sm);
  background: var(--dh-field);
  color: var(--dh-ink);
  font: inherit;
  font-size: var(--text-xs);
}

.paper-list {
  list-style: none;
  margin: 0 0 14px;
  padding: 0;
}

.paper-list li {
  display: flex;
  gap: 14px;
  padding: 11px 0;
  border-bottom: 1px solid var(--dh-line);
}

.paper-list li:last-child {
  border-bottom: 0;
}

.paper-index {
  flex-shrink: 0;
  padding-top: 2px;
  color: var(--dh-accent);
  font-size: var(--text-2xs);
  font-variant-numeric: tabular-nums;
}

.paper-copy {
  min-width: 0;
}

.paper-title {
  margin: 0;
  color: var(--dh-ink);
  font-size: var(--text-sm);
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.paper-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 10px;
  margin: var(--space-1) 0 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
}

.paper-year {
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-accent);
  font: inherit;
  font-size: var(--text-2xs);
  cursor: pointer;
}

.paper-year:hover {
  text-decoration: underline;
}

.sch-counts {
  list-style: none;
  margin: 0;
  padding: 0;
}

.sch-counts li {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 0;
  border-bottom: 1px solid var(--dh-line);
  font-size: var(--text-xs);
}

.sch-counts li:last-child {
  border-bottom: 0;
}

.sch-counts button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
  overflow-wrap: anywhere;
}

.sch-counts button:hover {
  color: var(--dh-accent);
}

.sch-counts b {
  flex-shrink: 0;
  color: var(--dh-accent);
  font-weight: var(--weight-semibold);
  font-variant-numeric: tabular-nums;
}

.sch-peer {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 7px 9px;
  margin-top: 5px;
  border: 1px solid var(--dh-line);
  background: var(--dh-surface-2);
  color: var(--dh-ink);
  font: inherit;
  font-size: var(--text-xs);
  text-align: left;
  cursor: pointer;
}

.sch-peer:hover {
  border-color: var(--dh-gold);
  color: var(--dh-accent);
}

.sch-peer em {
  flex-shrink: 0;
  color: var(--dh-ink-soft);
  font-style: normal;
  font-size: var(--text-2xs);
}

.sch-rel-group + .sch-rel-group {
  margin-top: 10px;
}

.sch-rel-predicate {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  letter-spacing: 0.04em;
}

.sch-rel-predicate em {
  font-style: normal;
  opacity: 0.7;
}

.sch-relations {
  list-style: none;
  margin: 0 0 10px;
  padding: 0;
}

.sch-relations li {
  padding: 7px 0;
  border-bottom: 1px solid var(--dh-line);
  font-size: var(--text-xs);
}

.sch-rel-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 5px;
}

.sch-rel-head button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-ink);
  font: inherit;
  font-weight: var(--weight-semibold);
  cursor: pointer;
}

.sch-rel-head button:hover {
  color: var(--dh-accent);
  text-decoration: underline;
}

.sch-rel-head span {
  color: var(--dh-ink-soft);
}

.sch-evidence {
  display: block;
  margin-top: 3px;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  line-height: var(--leading-body);
}

.sch-source {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  line-height: var(--leading-body);
  text-decoration: none;
  overflow-wrap: anywhere;
}

.sch-source em {
  color: var(--dh-accent);
  font-style: normal;
}

.sch-source:hover {
  color: var(--dh-ink);
}

.sch-empty {
  margin: 6px 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}

.sch-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
  max-width: 1160px;
  margin: 30px auto 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--dh-line);
}

.sch-footer-actions {
  display: flex;
  gap: var(--space-4);
}

.sch-error,
.sch-loading {
  max-width: 1160px;
  margin: var(--space-12) auto;
  color: var(--dh-ink-soft);
  text-align: center;
  font-size: var(--text-sm);
}

.sch-error {
  color: var(--dh-accent);
}

.sch-error-link {
  display: inline-block;
  margin-left: 10px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-accent);
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
}

.link-btn {
  padding: 0;
  border: 0;
  background: none;
  color: var(--dh-accent);
  font: inherit;
  cursor: pointer;
}

/* 文字按钮的悬停反馈：与本页 .sch-error-link 同款下划线，
   让「清除」这类纯文字按钮看起来可点。 */
.link-btn:hover {
  text-decoration: underline;
}

@media (max-width: 1023px) {
  .sch-columns {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 767px) {
  .scholar-page {
    padding: var(--space-4) 14px var(--space-8);
  }
  .sch-top {
    align-items: flex-start;
  }
  .sch-hero-inner {
    padding: var(--space-8) 22px var(--space-7);
  }
  .sch-panel {
    padding: var(--space-4);
  }
  .sch-search {
    max-width: none;
    width: 100%;
  }
  .sch-footer {
    align-items: flex-start;
  }
}
</style>
