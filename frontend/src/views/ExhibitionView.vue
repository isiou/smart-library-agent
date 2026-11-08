<script setup>
/**
 * 线上展览独立页。
 *
 * 一档展览需要可分享、可回看的固定地址，而不是挤在策展 tab 的侧栏预览里。
 * 页面只读取已发布展览；草稿仍由管理员在策展页管理。
 * 展项条目在本页抽屉中就地展开（与特藏展厅共用 `ItemDetailDrawer`），
 * 不把读者带离展览语境。
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import * as api from '../api/specialCollection'
import AppIcon from '../components/common/AppIcon.vue'
import { extractErrorMessage } from '../api/client'
import { EXHIBITION_STATUS } from '../utils/displayLabels'
import { scrollBehavior } from '../utils/motion'
import { safeExternalUrl } from '../utils/url'
import { useAuthStore } from '../stores/auth'

// 详情抽屉与特藏展厅共用；异步加载保持展览页首屏轻量。
const ItemDetailDrawer = defineAsyncComponent(() => import('../components/special/ItemDetailDrawer.vue'))

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const exhibition = ref(null)
const siblings = ref([])
const loading = ref(true)
const error = ref('')
/** 就地展开的展项条目 id（抽屉），为空即关闭。 */
const detailItemId = ref(null)
/** 当前浏览到的章节序号，供吸顶导航高亮；滚动监听在 onMounted 挂载。 */
const activeSection = ref(0)
let loadSeq = 0
let scrollFrame = 0

const MOTIFS = new Set(['sea', 'architecture', 'sound', 'heritage', 'mangrove'])
const SOURCE_KIND_LABEL = {
  official: '官网',
  library: '图书馆',
  reference: '参考资料',
  external: '外部资源',
}

const motif = computed(() => {
  const value = exhibition.value?.layout?.cover?.motif
  return MOTIFS.has(value) ? value : 'heritage'
})

/** 展览标题多在冒号处分为主标题与副题，按语义断行比让浏览器随机断字更稳。 */
const titleLines = computed(() => {
  const text = String(exhibition.value?.title || '')
  const index = text.indexOf('：')
  return index > 0 ? [text.slice(0, index + 1), text.slice(index + 1)] : [text]
})

const sections = computed(() => {
  const data = exhibition.value
  if (!data) return []
  const stops = [...(data.stops || [])].sort((a, b) => (a.order || 0) - (b.order || 0))
  if (data.sections?.length) {
    const grouped = data.sections
      .map((section, index) => ({
        ...section,
        stops: stops.filter((stop) => (stop.section_index || 0) === index),
      }))
      .filter((section) => section.stops.length)
    if (grouped.length) return grouped
  }
  return stops.length ? [{ title: '参观动线', description: '', stops }] : []
})

const totalStops = computed(() => (exhibition.value?.stops || []).length)

const safeSources = computed(() =>
  (exhibition.value?.sources || [])
    .map((source) => ({
      ...source,
      href: safeExternalUrl(source.url),
      kindLabel: SOURCE_KIND_LABEL[source.kind] || '来源',
    }))
    .filter((source) => source.href),
)

const graphNodes = computed(() => (exhibition.value?.graph_nodes || []).filter((node) => node?.name))

const position = computed(() => {
  const id = exhibition.value?.id
  const index = siblings.value.findIndex((row) => row.id === id)
  return {
    index,
    prev: index > 0 ? siblings.value[index - 1] : null,
    next: index >= 0 && index < siblings.value.length - 1 ? siblings.value[index + 1] : null,
  }
})

/** 已知状态（draft/published/archived，白名单见 displayLabels.EXHIBITION_STATUS）
 * 返回对应文案；空值或未知非空取值返回空串，由模板不渲染徽章 ——
 * 未知状态不能冒充任何具体状态（也不回显原始枚举值）冒充馆方口径。 */
function statusLabel(status) {
  const key = String(status || '').trim()
  return EXHIBITION_STATUS[key] || ''
}

async function load(id) {
  if (!id) return
  const ticket = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const [detail, list] = await Promise.all([api.getExhibition(id), api.listExhibitions().catch(() => [])])
    if (ticket !== loadSeq) return
    exhibition.value = detail
    siblings.value = Array.isArray(list) ? list : []
    // 上一档/下一档展览复用同一组件实例；不重置滚动位置会落在新展览的页脚。
    activeSection.value = 0
    detailItemId.value = null
    if (typeof window !== 'undefined') window.scrollTo({ top: 0 })
  } catch (e) {
    if (ticket === loadSeq) {
      exhibition.value = null
      error.value = extractErrorMessage(e, '展览不存在或尚未发布')
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

function backToCuration() {
  router.push({ name: 'special', query: { tab: 'curation' } })
}

/** 游客的登录入口：沿用 `/chat?login=1` 拉起登录框的既有路径，登录成功按 redirect 回本页。 */
function goLogin() {
  router.push({ name: 'chat', query: { login: '1', redirect: route.fullPath } })
}

function backToSpecial() {
  router.push({ name: 'special', query: { tab: 'items' } })
}

function scrollToSection(index) {
  const target = document.getElementById(`exhibition-section-${index}`)
  target?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
}

/** 滚动时更新吸顶导航的高亮章：取视口里第一个还没滚过的章节。 */
function onScroll() {
  if (scrollFrame) return
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0
    const nodes = document.querySelectorAll('.exh-section')
    const anchor = 120
    let current = 0
    nodes.forEach((node, index) => {
      if (node.getBoundingClientRect().top - anchor <= 0) current = index
    })
    activeSection.value = current
  })
}

onMounted(() => {
  load(route.params.id)
  window.addEventListener('scroll', onScroll, { passive: true })
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  if (scrollFrame) cancelAnimationFrame(scrollFrame)
})

watch(
  () => route.params.id,
  (id) => load(id),
)

function openScholar(stop) {
  if (stop?.is_scholar && stop.item_id) {
    router.push({ name: 'scholar-profile', params: { id: stop.item_id } })
  }
}

/** 抽屉里的学人入口：条目本身就是学人档案，直接进档案页。 */
function openScholarItem(item) {
  if (!item?.id) return
  detailItemId.value = null
  router.push({ name: 'scholar-profile', params: { id: item.id } })
}

/** 展项条目在本页抽屉中就地展开，不跳去特藏展厅。 */
function openItem(stop) {
  if (stop?.item_id) detailItemId.value = Number(stop.item_id)
}

function openGraph(name, mode = 'subject') {
  const value = String(name || '').trim()
  if (value) router.push({ name: 'special', query: { tab: 'graph', [mode]: value } })
}

/** 抽屉事件转到图谱：实体按名称聚焦，关键词走关键词聚焦。 */
function openInGraph(name) {
  openGraph(name, 'subject')
}

function openKeywordInGraph(keyword) {
  openGraph(keyword, 'keyword')
}

function openExhibition(row) {
  if (row?.id) router.push({ name: 'exhibition', params: { id: row.id } })
}
</script>

<template>
  <div class="exhibition-page">
    <header class="exh-top">
      <button class="btn btn-secondary btn-sm" type="button" @click="backToCuration">
        <AppIcon name="arrow-left" :size="13" /> 返回策展
      </button>
      <div class="exh-top-side">
        <span v-if="exhibition && statusLabel(exhibition.status)" class="exh-status">
          {{ statusLabel(exhibition.status) }}
        </span>
        <!-- 独立展厅没有应用顶栏，游客的登录入口放在页头行；主题化样式，不用蓝色 CTA。 -->
        <button v-if="!auth.isAuthenticated" class="exh-login" type="button" @click="goLogin">登录</button>
      </div>
    </header>

    <p v-if="error" class="exh-error" role="alert">
      {{ error }}
      <button class="exh-error-link" type="button" @click="load(route.params.id)">重试</button>
    </p>
    <p v-else-if="loading" class="exh-loading">正在载入展览…</p>

    <template v-else-if="exhibition">
      <section class="exh-hero dh-motif" :class="`dh-motif--${motif}`">
        <div class="exh-hero-inner">
          <p class="exh-kicker">线上策展</p>
          <h1>
            <span v-for="line in titleLines" :key="line">{{ line }}</span>
          </h1>
          <p v-if="exhibition.subtitle" class="exh-subtitle">{{ exhibition.subtitle }}</p>
          <p class="exh-meta">
            <span v-if="exhibition.period">{{ exhibition.period }}</span>
            <span v-if="exhibition.curator">{{ exhibition.curator }}</span>
            <span>{{ sections.length }} 章 / {{ totalStops }} 个展项</span>
          </p>
          <p v-if="exhibition.description" class="exh-statement">{{ exhibition.description }}</p>
        </div>
      </section>

      <div class="exh-body">
        <section v-if="exhibition.narrative" class="exh-lede">
          <h2>策展说明</h2>
          <p>{{ exhibition.narrative }}</p>
        </section>

        <nav v-if="sections.length > 1" class="exh-nav" aria-label="章节导航">
          <button
            v-for="(section, index) in sections"
            :key="index"
            type="button"
            :class="{ active: activeSection === index }"
            :aria-current="activeSection === index ? 'true' : undefined"
            @click="scrollToSection(index)"
          >
            <span>{{ String(index + 1).padStart(2, '0') }}</span>
            {{ section.title }}
          </button>
        </nav>

        <section v-if="!sections.length" class="empty-state">
          <AppIcon name="book-open" :size="36" />
          <p>这场展览还没有可浏览的展项</p>
          <span class="muted small">策展内容补充后，章节与展项会显示在这里。</span>
        </section>

        <section
          v-for="(section, index) in sections"
          :id="`exhibition-section-${index}`"
          :key="index"
          class="exh-section"
        >
          <header class="exh-section-head">
            <span class="exh-section-no">{{ String(index + 1).padStart(2, '0') }}</span>
            <div>
              <h2>{{ section.title }}</h2>
              <p v-if="section.description">{{ section.description }}</p>
            </div>
          </header>

          <div class="exh-stop-grid">
            <article v-for="stop in section.stops" :key="stop.item_id" class="exh-stop">
              <div class="exh-stop-top">
                <span class="exh-stop-order">{{ String(stop.order + 1).padStart(2, '0') }}</span>
                <span v-if="stop.collection_type_label" class="exh-badge">
                  {{ stop.collection_type_label }}
                </span>
              </div>
              <h3>{{ stop.title || stop.item_title }}</h3>
              <p v-if="stop.creator || stop.era" class="exh-stop-meta">
                {{ [stop.creator, stop.era].filter(Boolean).join(' · ') }}
              </p>
              <p class="exh-caption">{{ stop.caption }}</p>
              <div class="exh-stop-actions">
                <button
                  v-if="stop.is_scholar && stop.item_id"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="openScholar(stop)"
                >
                  学人档案
                </button>
                <button
                  v-else-if="stop.item_id"
                  class="btn btn-secondary btn-sm"
                  type="button"
                  @click="openItem(stop)"
                >
                  查看条目
                </button>
                <a
                  v-if="safeExternalUrl(stop.source_url)"
                  class="exh-source-link"
                  :href="safeExternalUrl(stop.source_url)"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  原始条目
                </a>
              </div>
            </article>
          </div>
        </section>

        <section class="exh-aside">
          <div v-if="exhibition.tags?.length" class="exh-aside-block">
            <h2>标签</h2>
            <div class="exh-chips">
              <button
                v-for="tag in exhibition.tags"
                :key="tag"
                type="button"
                class="exh-chip"
                @click="openGraph(tag, 'keyword')"
              >
                {{ tag }}
              </button>
            </div>
          </div>

          <div v-if="graphNodes.length" class="exh-aside-block">
            <h2>关联实体</h2>
            <div class="exh-chips">
              <button
                v-for="node in graphNodes"
                :key="node.name"
                type="button"
                class="exh-chip"
                @click="openGraph(node.name)"
              >
                {{ node.name }}<em v-if="node.relation">{{ node.relation }}</em>
              </button>
            </div>
          </div>

          <div v-if="safeSources.length" class="exh-aside-block">
            <h2>资料来源</h2>
            <ul class="exh-sources">
              <li v-for="source in safeSources" :key="source.url">
                <span class="exh-source-kind">{{ source.kindLabel }}</span>
                <a :href="source.href" target="_blank" rel="noopener noreferrer">{{ source.label }}</a>
              </li>
            </ul>
          </div>
        </section>
      </div>

      <footer class="exh-footer">
        <div class="exh-pager">
          <button
            v-if="position.prev"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="openExhibition(position.prev)"
          >
            <AppIcon name="arrow-left" :size="13" /> {{ position.prev.title }}
          </button>
          <button
            v-if="position.next"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="openExhibition(position.next)"
          >
            {{ position.next.title }} <AppIcon name="arrow-right" :size="13" />
          </button>
        </div>
        <button class="btn btn-secondary btn-sm" type="button" @click="backToSpecial">返回特藏</button>
      </footer>
    </template>

    <!-- 展项条目详情：与特藏展厅共用同一抽屉，在展览语境内展开 -->
    <ItemDetailDrawer
      v-if="detailItemId"
      :item-id="detailItemId"
      :is-admin="auth.isAdmin"
      @close="detailItemId = null"
      @focus-in-graph="openInGraph"
      @focus-keyword="openKeywordInGraph"
      @open-scholar="openScholarItem"
    />
  </div>
</template>

<style scoped>
.exhibition-page {
  /* dh 色板正典在 style.css（亮暗两套），本页直接使用。 */
  min-height: 100vh;
  padding: var(--space-6) var(--space-9) var(--space-12);
  color: var(--dh-ink);
  background: var(--dh-paper);
}

.exh-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  max-width: 1160px;
  margin: 0 auto var(--space-4);
}

.exh-top-side {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.exh-status {
  padding: 3px 10px;
  border: 1px solid var(--dh-line);
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}

/* 登录入口与本页其它可点小件（章节按钮 / 标签 chip）同一副面孔：细边框 + 暖纸底，
   悬停取赭红强调色；不使用全局 btn-cta —— 蓝色与 DH 主题冲突。 */
.exh-login {
  padding: 3px 12px;
  border: 1px solid var(--dh-line);
  background: var(--dh-surface);
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  cursor: pointer;
}

.exh-login:hover {
  border-color: var(--dh-accent);
  color: var(--dh-accent);
}

.exh-hero {
  max-width: 1160px;
  min-height: 360px;
  margin: 0 auto var(--space-7);
  border: 1px solid var(--dh-text-warm-10);
  color: var(--dh-text-warm);
  display: flex;
  align-items: flex-end;
}

.exh-hero-inner {
  width: 100%;
  max-width: 900px;
  padding: var(--space-13) var(--space-12) 42px;
}

.exh-kicker {
  margin: 0 0 var(--space-3);
  color: var(--dh-border-warm);
  font-size: var(--text-xs);
  letter-spacing: 0.18em;
}

.exh-hero h1 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(1.9rem, 3.6vw, 2.85rem);
  font-weight: var(--weight-medium);
  line-height: 1.24;
  letter-spacing: 0.04em;
}

.exh-hero h1 span {
  display: block;
}

.exh-subtitle {
  margin: var(--space-3) 0 0;
  color: color-mix(in srgb, var(--dh-text-warm) 86%, transparent);
  font-size: var(--text-body-md);
  line-height: var(--leading-loose);
}

.exh-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) 18px;
  margin: 18px 0 0;
  color: var(--dh-text-warm-62);
  font-size: var(--text-xs);
}

.exh-statement {
  max-width: 76ch;
  margin: var(--space-5) 0 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--dh-text-warm-18);
  color: color-mix(in srgb, var(--dh-text-warm) 78%, transparent);
  font-size: var(--text-sm);
  line-height: 1.8;
}

.exh-body {
  max-width: 1160px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 30px;
}

.exh-lede {
  max-width: 900px;
  padding: var(--space-1) 0 var(--space-2);
}

.exh-lede h2 {
  margin: 0 0 10px;
  font-family: var(--font-serif);
  font-size: 1.35rem;
}

.exh-lede p {
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-md);
  line-height: 1.95;
}

.exh-nav {
  /* 吸顶：长展览滚动中章节跳转始终可用；暖纸底压住下方内容 */
  position: sticky;
  top: 0;
  z-index: var(--z-menu);
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: 10px 0;
  background: var(--dh-paper);
  border-bottom: 1px solid var(--dh-line);
}

.exh-nav button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 7px var(--space-3);
  border: 1px solid var(--dh-line);
  background: var(--dh-surface);
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  cursor: pointer;
}

.exh-nav button span {
  color: var(--dh-accent);
  font-variant-numeric: tabular-nums;
}

.exh-nav button:hover {
  border-color: var(--dh-accent);
  color: var(--dh-accent);
}

.exh-nav button.active {
  border-color: var(--dh-accent);
  background: var(--dh-surface-2);
  color: var(--dh-ink);
}

.exh-section {
  padding-top: 10px;
  border-top: 1px solid var(--dh-line);
  /* 吸顶导航约 56px：锚点跳转时章标题不被导航盖住 */
  scroll-margin-top: 76px;
}

.exh-section-head {
  display: flex;
  gap: 18px;
  margin-bottom: 18px;
}

.exh-section-no {
  color: var(--dh-accent);
  font-size: var(--text-sm);
  font-variant-numeric: tabular-nums;
  padding-top: var(--space-1);
}

.exh-section-head h2 {
  margin: 0 0 var(--space-1);
  font-family: var(--font-serif);
  font-size: 1.5rem;
  font-weight: var(--weight-semibold);
}

.exh-section-head p {
  max-width: 74ch;
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
  line-height: 1.75;
}

.exh-stop-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.exh-stop {
  display: flex;
  flex-direction: column;
  padding: 18px;
  border: 1px solid var(--dh-line);
  background: var(--dh-surface);
}

.exh-stop-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.exh-stop-order {
  color: var(--dh-accent);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.exh-badge {
  padding: 2px var(--space-2);
  border: 1px solid var(--dh-line);
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
}

.exh-stop h3 {
  display: -webkit-box;
  overflow: hidden;
  /* 定高两行：与展厅藏品卡同一规则，题名行数不齐时下方各行仍对齐 */
  min-height: 3.36em;
  margin: 0 0 6px;
  font-family: var(--font-serif);
  font-size: 1.12rem;
  line-height: var(--leading-normal);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.exh-stop-meta {
  overflow: hidden;
  margin: 0 0 10px;
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  white-space: nowrap;
  text-overflow: ellipsis;
}

.exh-caption {
  display: -webkit-box;
  overflow: hidden;
  /* 定高四行：展项说明长短不一时，同排卡片的分隔线与按钮行对齐 */
  min-height: 93px;
  margin: 0 0 10px;
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
  line-height: 1.8;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 4;
}

.exh-stop-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  /* 钉底：说明行数不同时按钮行仍贴卡片底部 */
  margin-top: auto;
  padding-top: var(--space-3);
  border-top: 1px solid var(--dh-line);
}

.exh-source-link {
  color: var(--dh-accent);
  font-size: var(--text-xs);
  text-decoration: none;
}

.exh-source-link:hover {
  text-decoration: underline;
}

.exh-aside {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--space-4);
  padding-top: var(--space-2);
  border-top: 1px solid var(--dh-line);
}

.exh-aside-block h2 {
  margin: 0 0 10px;
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
  color: var(--dh-ink-soft);
}

.exh-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.exh-chip {
  padding: var(--space-1) 9px;
  border: 1px solid var(--dh-line);
  background: var(--dh-surface);
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  cursor: pointer;
}

.exh-chip em {
  margin-left: 5px;
  color: var(--dh-accent);
  font-style: normal;
  font-size: var(--text-2xs);
}

.exh-chip:hover {
  border-color: var(--dh-accent);
  color: var(--dh-accent);
}

.exh-sources {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.exh-sources li {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.exh-source-kind {
  flex-shrink: 0;
  color: var(--dh-accent);
  font-size: var(--text-2xs);
}

.exh-sources a {
  color: var(--dh-ink);
  text-decoration: none;
  border-bottom: 1px solid var(--dh-line);
}

.exh-sources a:hover {
  border-bottom-color: var(--dh-accent);
}

.exh-footer {
  max-width: 1160px;
  margin: var(--space-9) auto 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--dh-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.exh-pager {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.exh-error,
.exh-loading {
  max-width: 1160px;
  margin: var(--space-12) auto;
  color: var(--dh-ink-soft);
  text-align: center;
}

.exh-error {
  color: var(--dh-accent);
}

.exh-error-link {
  margin-left: var(--space-2);
  border: 0;
  border-bottom: 1px solid currentColor;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}

@media (max-width: 767px) {
  .exhibition-page {
    padding: var(--space-4) var(--space-4) var(--space-8);
  }
  .exh-hero-inner {
    padding: 34px 22px var(--space-7);
  }
  .exh-stop-grid {
    grid-template-columns: 1fr;
  }
}
</style>
