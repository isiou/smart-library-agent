<script setup>
/**
 * 学者档案页。
 *
 * ## 为什么是独立页面而不是抽展
 *
 * 抽展宽度有限，而一位学者的档案里有三样彼此独立的东西要看：
 * **论文列表**（几十到上百篇）、**关系与依据**（可溯源）、**同机构的其他学人**（延伸阅读）。
 * 挤在一条窄栏里只能上下堆叠，读起来很累。独立页面还带来两个实际好处：
 * 可以收藏、可以把链接发给别人。
 *
 * ## 论文是解析出来的，不是 AI 写的
 *
 * 学人档案的正文每行就是一篇论文（`题名 | 期刊 | 年份`），由后端确定性解析。
 * 页面只做展示与筛选 —— **不在这里重新解析**，否则格式一变就有两处会错。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import * as api from '../api/specialCollection'
import AppIcon from '../components/common/AppIcon.vue'

const route = useRoute()
const router = useRouter()

const profile = ref(null)
const loading = ref(false)
const error = ref('')

const paperQuery = ref('')
const yearFilter = ref('')
const visiblePapers = ref(30)
const showAllRelations = ref(false)

async function load(id) {
  if (!id) return
  loading.value = true
  error.value = ''
  try {
    profile.value = await api.getScholarProfile(id)
    visiblePapers.value = 30
    paperQuery.value = ''
    yearFilter.value = ''
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '加载档案失败'
    profile.value = null
  } finally {
    loading.value = false
  }
}

onMounted(() => load(route.params.id))
watch(() => route.params.id, load)

/** 论文很多，本地筛选即可 —— 一位学者最多几百篇，不值得再打一次接口。 */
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

function pickYear(year) {
  yearFilter.value = yearFilter.value === year ? '' : year
  visiblePapers.value = 30
}

function openScholar(itemId) {
  router.push({ name: 'scholar-profile', params: { id: itemId } })
}

function backToSpecial() {
  router.push({ name: 'special' })
}

function evidenceOf(relation) {
  return relation?.source_span || relation?.evidence || ''
}

const VISIBLE_RELATIONS = 10
</script>

<template>
  <div class="profile-view">
    <header class="page-head">
      <button class="btn btn-secondary btn-sm" @click="backToSpecial">
        <AppIcon name="arrow-left" :size="13" /> 返回特藏
      </button>
      <h1>
        <AppIcon name="user" :size="22" />
        {{ profile?.title || '学者档案' }}
      </h1>
      <p v-if="profile" class="sub">
        {{ profile.paper_count }} 篇论文
        <template v-if="profile.year_min">· {{ profile.year_min }}–{{ profile.year_max }}</template>
        <template v-if="profile.orgs.length">
          ·
          {{
            profile.orgs
              .map((o) => o.name)
              .slice(0, 3)
              .join('、')
          }}
        </template>
      </p>
    </header>

    <p v-if="error" class="alert">{{ error }}</p>
    <p v-else-if="loading" class="muted pad">加载中…</p>

    <template v-else-if="profile">
      <!-- 年份分布：学者活跃期一眼可见 -->
      <section v-if="yearBars.length" class="panel">
        <h3>发表年份分布</h3>
        <div class="year-chart">
          <button
            v-for="bar in yearBars"
            :key="bar.name"
            class="year-bar"
            :class="{ active: yearFilter === bar.name }"
            :title="`${bar.name} 年 ${bar.count} 篇（点击筛选）`"
            @click="pickYear(bar.name)"
          >
            <span class="bar-fill" :style="{ height: `${bar.height}%` }"></span>
            <span class="bar-label">{{ bar.name }}</span>
          </button>
        </div>
        <p v-if="yearFilter" class="muted small">
          已筛选 {{ yearFilter }} 年 ·
          <button class="link-btn" @click="pickYear(yearFilter)">清除</button>
        </p>
      </section>

      <div class="columns">
        <!-- 论文列表 -->
        <section class="panel papers">
          <header class="block-head">
            <h3>
              论文列表 <span class="muted">（{{ filteredPapers.length }} 篇）</span>
            </h3>
            <input v-model="paperQuery" type="search" placeholder="在论文题名 / 期刊中筛选" />
          </header>

          <p v-if="!filteredPapers.length" class="muted small">没有符合条件的论文。</p>
          <ol v-else class="paper-list">
            <li v-for="(paper, i) in shownPapers" :key="i">
              <span class="paper-title">{{ paper.title }}</span>
              <span class="paper-meta">
                <em v-if="paper.venue">{{ paper.venue }}</em>
                <b v-if="paper.year">{{ paper.year }}</b>
              </span>
            </li>
          </ol>

          <button
            v-if="filteredPapers.length > visiblePapers"
            class="btn btn-secondary btn-sm"
            @click="visiblePapers += 30"
          >
            再看 30 篇（还有 {{ filteredPapers.length - visiblePapers }} 篇）
          </button>
        </section>

        <!-- 关系 + 同机构学人 -->
        <aside class="side-col">
          <section class="panel">
            <h3>主要期刊</h3>
            <ul class="counts">
              <li v-for="venue in profile.venues" :key="venue.name">
                <span>{{ venue.name }}</span
                ><b>{{ venue.count }}</b>
              </li>
            </ul>
            <p v-if="!profile.venues.length" class="muted small">未记录期刊。</p>
          </section>

          <section v-if="profile.orgs.length" class="panel">
            <h3>任职机构</h3>
            <ul class="counts">
              <li v-for="org in profile.orgs" :key="org.name">
                <span>{{ org.name }}</span
                ><b>{{ org.count }}</b>
              </li>
            </ul>
          </section>

          <section v-if="profile.peers.length" class="panel">
            <h3>
              同机构学人 <span class="muted">（{{ profile.peers.length }}）</span>
            </h3>
            <p class="muted small">与这位学者任职于同一机构的其他学人 —— 数据里真实存在的关系。</p>
            <button
              v-for="peer in profile.peers"
              :key="peer.item_id"
              class="peer"
              @click="openScholar(peer.item_id)"
            >
              <span>{{ peer.name }}</span>
              <em>{{ peer.shared_orgs }} 个共同机构</em>
            </button>
          </section>

          <section class="panel">
            <h3>关系与原文依据</h3>
            <p v-if="!profile.relations.length" class="muted small">还没有抽取关系。</p>
            <ul v-else class="relations">
              <li
                v-for="(relation, i) in profile.relations.slice(
                  0,
                  showAllRelations ? profile.relations.length : VISIBLE_RELATIONS,
                )"
                :key="i"
              >
                <span class="rel-head">
                  <b>{{ relation.subject }}</b>
                  <em>{{ relation.predicate }}</em>
                  <b>{{ relation.object }}</b>
                </span>
                <span v-if="evidenceOf(relation)" class="evidence"> 依据：{{ evidenceOf(relation) }} </span>
              </li>
            </ul>
            <button
              v-if="profile.relations.length > VISIBLE_RELATIONS"
              class="btn btn-secondary btn-sm"
              @click="showAllRelations = !showAllRelations"
            >
              {{ showAllRelations ? '收起' : `展开其余 ${profile.relations.length - VISIBLE_RELATIONS} 条` }}
            </button>
          </section>

          <section v-if="profile.source_url" class="panel">
            <h3>来源</h3>
            <a :href="profile.source_url" target="_blank" rel="noreferrer">{{ profile.source_url }}</a>
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.profile-view {
  max-width: 1240px;
  margin: 0 auto;
  padding: var(--space-5) var(--space-4);
}
.page-head {
  margin-bottom: var(--space-4);
}
.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-3) 0 var(--space-1);
  font-size: 24px;
}
.sub {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.panel {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  margin-bottom: var(--space-3);
}
.panel h3 {
  margin: 0 0 var(--space-3);
  font-size: 15px;
}
.columns {
  display: grid;
  grid-template-columns: 1fr 340px;
  gap: var(--space-3);
  align-items: start;
}
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
}
.block-head h3 {
  margin: 0;
}
.block-head input {
  flex: 1;
  min-width: 200px;
  padding: 7px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  font-size: 13px;
}
.year-chart {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 96px;
  overflow-x: auto;
  padding-bottom: 2px;
}
.year-bar {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  min-width: 30px;
  height: 100%;
  background: none;
  border: none;
  cursor: pointer;
  padding: 0;
}
.bar-fill {
  width: 16px;
  background: var(--color-primary);
  opacity: 0.72;
  border-radius: 2px 2px 0 0;
  transition: opacity 0.15s;
}
.year-bar:hover .bar-fill,
.year-bar.active .bar-fill {
  opacity: 1;
}
.year-bar.active .bar-label {
  color: var(--color-primary);
  font-weight: 600;
}
.bar-label {
  font-size: 10.5px;
  color: var(--color-text-muted);
}
.paper-list {
  margin: 0 0 var(--space-3);
  padding-left: 22px;
}
.paper-list li {
  margin-bottom: 10px;
  font-size: 13.5px;
  line-height: 1.6;
}
.paper-title {
  display: block;
  color: var(--color-text);
}
.paper-meta {
  display: block;
  font-size: 12px;
  color: var(--color-text-muted);
  margin-top: 2px;
}
.paper-meta em {
  font-style: italic;
  margin-right: 8px;
}
.paper-meta b {
  color: var(--color-primary);
}
.counts {
  list-style: none;
  margin: 0;
  padding: 0;
}
.counts li {
  display: flex;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 5px 0;
  border-bottom: 1px solid var(--color-border-light);
  font-size: 12.5px;
}
.counts b {
  color: var(--color-primary);
  flex-shrink: 0;
}
.peer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 7px 9px;
  margin-bottom: 5px;
  background: var(--color-bg);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-sm);
  cursor: pointer;
  font-size: 13px;
  text-align: left;
}
.peer:hover {
  border-color: var(--color-primary);
}
.peer em {
  font-style: normal;
  font-size: 11.5px;
  color: var(--color-text-muted);
  flex-shrink: 0;
}
.relations {
  list-style: none;
  margin: 0 0 var(--space-2);
  padding: 0;
}
.relations li {
  padding: 6px 0;
  border-bottom: 1px solid var(--color-border-light);
  font-size: 12.5px;
}
.rel-head em {
  font-style: normal;
  color: var(--color-primary);
  margin: 0 5px;
}
.evidence {
  display: block;
  font-size: 11.5px;
  color: var(--color-text-muted);
  margin-top: 3px;
  line-height: 1.6;
}
.link-btn {
  background: none;
  border: none;
  color: var(--color-primary);
  cursor: pointer;
  font-size: 12px;
  padding: 0;
}
.panel a {
  font-size: 12.5px;
  word-break: break-all;
  color: var(--color-primary);
}
.muted {
  color: var(--color-text-muted);
}
.small {
  font-size: 12px;
}
.pad {
  padding: var(--space-5);
}
.alert {
  padding: var(--space-3);
  background: var(--color-bg);
  border-left: 3px solid var(--color-error);
  border-radius: var(--radius-sm);
  color: var(--color-error);
  font-size: var(--text-sm);
}
@media (max-width: 1000px) {
  .columns {
    grid-template-columns: 1fr;
  }
}
</style>
