<script setup>
/**
 * 特藏数字人文（Tier 2.5）
 *
 * 赛题方向「（三）2 数字人文与特藏活化」。三个能力：
 *   1. 特藏整理与检索（结构化 + 语义）
 *   2. 知识图谱可视化（力导向图，可点边查看原文依据）
 *   3. AI 辅助虚拟策展（生成展线，可沿动线浏览）
 *
 * 图谱由 GraphCanvas / Cytoscape 渲染；本页面负责资源检索、管理与功能间联动。
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import * as api from '../api/specialCollection'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import AppIcon from '../components/common/AppIcon.vue'
import GraphCanvas from '../components/special/GraphCanvas.vue'
import ItemDetailDrawer from '../components/special/ItemDetailDrawer.vue'
import { categoryLabel } from '../utils/displayLabels'

const auth = useAuthStore()
const router = useRouter()

const tab = ref('items')
const loading = ref(false)
const error = ref('')

const types = ref([])
const items = ref([])
const total = ref(0)
const page = ref(1)
const size = ref(12)
const keyword = ref('')
const typeFilter = ref('')

const semanticQuery = ref('')
const semanticHits = ref([])

const graph = ref({ nodes: [], edges: [], triple_count: 0 })
const graphStats = ref(null)

// 建立索引可能跑很久（10,417 条约 25 分钟），要给出进行中的反馈
const reindexing = ref(false)
const notice = ref('')
const editingItemId = ref(null)
const savingItem = ref(false)
const extractingItemId = ref(null)
const resourceForm = ref(emptyResourceForm())

function emptyResourceForm() {
  return {
    title: '',
    collection_type: 'minnan',
    creator: '',
    era: '',
    language: 'zh',
    carrier: '',
    description: '',
    content: '',
    source_url: '',
    keywords: '',
  }
}

/** 未索引的条目数 —— 决定要不要提醒管理员去建立索引。 */
const unindexedCount = computed(() => {
  if (!graphStats.value) return 0
  return Math.max((graphStats.value.items || 0) - (graphStats.value.indexed || 0), 0)
})
// 详情抽展（修复「无法显示详细档案」：卡片原本不可点击，没有任何详情入口）
const detailItemId = ref(null)
// 从详情里点「在图谱中聚焦」时把节点 id 传给图谱组件
const focusNodeId = ref('')

// 图谱有约 40 万条边，单次响应上限 1000。筛选是让图可读的主要手段。
const predicateFilter = ref('')
const subjectFilter = ref('')
const edgeLimit = ref(300)
const predicateOptions = computed(() => graphStats.value?.by_predicate || [])

const exhibitions = ref([])
const activeExhibition = ref(null)
const curationTheme = ref('')
const curationType = ref('')

// 类型 -> 颜色，图例与图谱共用
const TYPE_COLORS = {
  minnan: '#c0392b',
  hongshu: '#2e7d32',
  language: '#1565c0',
  other: '#6b7280',
  person: '#c0392b',
  place: '#2e7d32',
  org: '#1565c0',
  work: '#8e44ad',
  event: '#d68910',
  time: '#00838f',
  concept: '#6b7280',
}

function colorOf(kind) {
  return TYPE_COLORS[kind] || '#6b7280'
}

async function guard(fn) {
  loading.value = true
  error.value = ''
  try {
    return await fn()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '操作失败'
    return null
  } finally {
    loading.value = false
  }
}

async function loadTypes() {
  const data = await guard(() => api.listTypes())
  if (Array.isArray(data)) types.value = data
}

async function loadItems() {
  const data = await guard(() =>
    api.searchItems({
      q: keyword.value,
      collection_type: typeFilter.value,
      page: page.value,
      size: size.value,
    }),
  )
  if (data) {
    items.value = data.items || []
    total.value = data.total || 0
  }
}

/** Reset to page 1 before re-querying, else page 3 of a 1-page result shows nothing. */
function applyFilters() {
  page.value = 1
  loadItems()
}

/** Single-statement handlers only: Prettier splits multi-statement `@click` bodies
 *  onto separate lines and drops the separator, which makes them invalid JS. */
function goToPage(delta) {
  page.value = Math.max(1, page.value + delta)
  loadItems()
}

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))

/** 869 页靠点「下一页」是走不完的 —— 必须能直接跳到某一页。 */
function jumpToPage(value) {
  const target = Number(value)
  if (!Number.isFinite(target) || target <= 0) return
  page.value = Math.min(Math.round(target), totalPages.value)
  loadItems()
}

function changeSize(value) {
  size.value = Number(value)
  page.value = 1
  loadItems()
}

function startCreateResource() {
  editingItemId.value = null
  resourceForm.value = emptyResourceForm()
}

async function startEditResource(item) {
  const fullItem = await guard(() => api.getItem(item.id))
  if (!fullItem) return
  editingItemId.value = item.id
  resourceForm.value = {
    ...emptyResourceForm(),
    ...fullItem,
    keywords: Array.isArray(fullItem.keywords)
      ? fullItem.keywords.join('，')
      : fullItem.keywords && typeof fullItem.keywords === 'object'
        ? JSON.stringify(fullItem.keywords)
        : '',
  }
}

async function saveResource() {
  const form = resourceForm.value
  if (!form.title.trim()) {
    error.value = '请填写资源题名'
    return
  }
  savingItem.value = true
  error.value = ''
  try {
    let keywords = form.keywords.split(/[，,、]/).map((word) => word.trim()).filter(Boolean)
    if (editingItemId.value && form.keywords.trim().startsWith('{')) {
      try {
        keywords = JSON.parse(form.keywords)
      } catch {
        error.value = '结构化关键词 JSON 格式无效'
        return
      }
    }
    const payload = {
      ...form,
      title: form.title.trim(),
      keywords,
    }
    if (editingItemId.value) {
      await api.updateItem(editingItemId.value, payload)
      notice.value = '资源已更新；题名、责任者或正文变化后，请重新抽取关系。'
    } else {
      await api.createItem(payload)
      notice.value = '资源已创建。'
    }
    startCreateResource()
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '保存资源失败'
  } finally {
    savingItem.value = false
  }
}

async function extractResource(item) {
  extractingItemId.value = item.id
  error.value = ''
  try {
    const result = await api.extractItem(item.id)
    notice.value = `「${item.title}」已抽取 ${result?.triples ?? 0} 条关系。`
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '关系抽取失败'
  } finally {
    extractingItemId.value = null
  }
}

async function removeResource(item) {
  if (!window.confirm(`确定删除「${item.title}」？此操作会同时删除该资源的向量和关系数据。`)) return
  error.value = ''
  try {
    await api.deleteItem(item.id)
    notice.value = '资源及其关联数据已删除。'
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '删除资源失败'
  }
}

/** Switch tab and lazily load what that tab needs. */
function openTab(name) {
  tab.value = name
  if (name === 'graph') loadGraph()
  else if (name === 'curation') loadExhibitions()
}

async function runSemantic() {
  if (!semanticQuery.value.trim()) return
  const data = await guard(() => api.semanticSearch(semanticQuery.value.trim(), 8))
  if (data) semanticHits.value = data.items || []
}

async function loadGraph() {
  const params = { limit: edgeLimit.value }
  if (typeFilter.value) params.collection_type = typeFilter.value
  if (predicateFilter.value) params.predicate = predicateFilter.value
  if (subjectFilter.value.trim()) params.subject = subjectFilter.value.trim()
  const data = await guard(() => api.getGraph(params))
  if (data) {
    graph.value = data
  }
}

/** 点「从这里开始」的实体 —— 走和后端筛选同一条路径。 */
function focusSubject(name) {
  subjectFilter.value = subjectFilter.value === name ? '' : name
  loadGraph()
}

function clearSubject() {
  subjectFilter.value = ''
  loadGraph()
}

async function loadGraphStats() {
  const data = await guard(() => api.getGraphStats())
  if (data) graphStats.value = data
}

async function loadExhibitions() {
  const data = await guard(() => api.listExhibitions())
  if (Array.isArray(data)) exhibitions.value = data
}

/** 从展线停靠点直接打开学者档案。 */
function openStopProfile(stop) {
  const itemId = stop.item_id ?? stop.id
  if (itemId) router.push({ name: 'scholar-profile', params: { id: itemId } })
}

/**
 * 从展线停靠点跳到知识图谱并聚焦该学者。
 *
 * 这里要把「谁」写进后端的 subject 筛选中再载图 —— 直接设 focusNodeId 是没用的，
 * 因为那位学者可能根本不在当前这份图数据里（这正是之前「聚焦后空白」的成因）。
 */
function openStopInGraph(stop) {
  if (!stop.creator) return
  subjectFilter.value = stop.creator
  detailItemId.value = null
  focusNodeId.value = ''
  tab.value = 'graph'
  loadGraph()
}

async function openExhibition(id) {
  const data = await guard(() => api.getExhibition(id))
  if (data) activeExhibition.value = data
}

async function makeExhibition() {
  const data = await guard(() =>
    api.createExhibition({ theme: curationTheme.value, collection_type: curationType.value || null }),
  )
  if (data) {
    activeExhibition.value = data
    await loadExhibitions()
  }
}

/**
 * 建立向量索引。
 *
 * 开放数据导入只写 SQLite 行，索引必须显式触发；新条目因此可能暂时无法参与语义检索。
 */
async function reindexAll() {
  reindexing.value = true
  notice.value = ''
  try {
    const result = await api.reindexSpecial()
    const done = result?.indexed ?? result?.count ?? 0
    const failed = result?.failed ?? 0
    notice.value = `已建立索引 ${done} 条` + (failed ? `，失败 ${failed} 条（可重试）` : '') + '。'
    await loadItems()
    await loadGraphStats()
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '建立索引失败'
  } finally {
    reindexing.value = false
  }
}

async function rebuildAll() {
  await guard(() => api.rebuildGraph(typeFilter.value))
  await loadGraph()
  await loadGraphStats()
}

// ---------------- 详情与图谱联动 ----------------

/**
 * 打开条目详情。
 *
 * 学人档案走**独立页面**：它有论文列表、关系、同机构学人三块内容，
 * 挤在抽展的窄栏里读起来很累，而独立页面还能收藏、能分享链接。
 * 其他特藏内容量小，抽展就够了。
 */
function openDetail(item) {
  if (item.collection_type === 'hongshu') {
    router.push({ name: 'scholar-profile', params: { id: item.id } })
    return
  }
  detailItemId.value = item.id
}

/**
 * 学人卡片上显示结构化信息。
 *
 * `description` 本来就是结构化的（`共 184 篇论文；发表年份 2011–2020；主要单位：…`），
 * 直接截断显示会把最有用的两个数字埋在一段话里。这里只做展示解析，
 * 真值以档案页为准。
 */
function paperCountOf(item) {
  const matched = /共\s*(\d+)\s*篇/.exec(item.description || '')
  return matched ? Number(matched[1]) : null
}

function yearRangeOf(item) {
  const matched = /发表年份\s*([\d–\-—~]+)/.exec(item.description || '')
  return matched ? matched[1] : ''
}

function orgsOf(item) {
  const matched = /主要单位[：:]\s*([^；]+)/.exec(item.description || '')
  if (!matched) return []
  return matched[1]
    .split(/[、,，]/)
    .map((part) => part.trim())
    .filter(Boolean)
    .slice(0, 3)
}

function closeDetail() {
  detailItemId.value = null
}

/** 从详情跳到图谱并聚焦该实体（图谱节点 id 形如 `person:林鹏`）。 */
function focusInGraph(nodeId) {
  // **必须先关掉抽展**：它是 `position: fixed; inset: 0; z-index: 60`，
  // 不关就整个盖住图谱 —— 用户点了按钮只看到抽展还在，会以为按钮没反应。
  detailItemId.value = null
  focusNodeId.value = ''
  tab.value = 'graph'
  // 值必须**每次都变**，否则连续聚焦同一个实体会因为值相同而不触发子组件的 watcher。
  // 先置空再赋值（用 nextTick 保证中间态被观察到），这样重复点击也有反馈。
  nextTick(() => {
    focusNodeId.value = nodeId
  })
  if (!graph.value.nodes.length) {
    loadGraph()
  }
}

/** 图谱里点「查看完整档案」：反查特藏条目并打开。 */
async function openDetailByName(nodeId) {
  const name = String(nodeId).split(':').slice(1).join(':')
  if (!name) return
  keyword.value = name
  page.value = 1
  await loadItems()
  tab.value = 'items'
  const hit = items.value.find((it) => it.creator === name || it.title === name)
  if (hit) detailItemId.value = hit.id
}

onMounted(async () => {
  await loadTypes()
  await loadItems()
  await loadGraphStats()
})
</script>

<template>
  <div class="special-view">
    <header class="page-head">
      <div>
        <h1><AppIcon name="building" :size="22" /> 特藏数字人文</h1>
        <p class="sub">闽南地方文献 · 红树学人档案 · 语言文化资料 —— 整理、知识图谱与 AI 策展</p>
      </div>
      <div class="head-right">
        <div v-if="graphStats" class="stats">
          <span
            ><strong>{{ graphStats.items }}</strong> 件特藏</span
          >
          <span
            ><strong>{{ graphStats.triples }}</strong> 条关系</span
          >
        </div>
        <!--
          建立索引是**整个特藏页**的管理操作，所以放在页头而不是某个 tab 的筛选栏里。
          早先它只出现在「知识图谱」tab —— 而「未索引」标签是在「特藏资源」tab 的卡片上，
          于是问题出现在一个地方、按钮在另一个地方，用户根本找不到。
          入口必须和它要解决的问题放在一起。
        -->
        <div v-if="auth.isAdmin" class="admin-actions">
          <span v-if="unindexedCount" class="unindexed">{{ unindexedCount }} 条未索引</span>
          <span v-else-if="graphStats" class="indexed-ok">已全部索引</span>
          <button class="btn btn-secondary btn-sm" :disabled="reindexing" @click="reindexAll">
            <AppIcon name="refresh-cw" :size="13" />
            {{ reindexing ? '建立索引中…' : '建立向量索引' }}
          </button>
        </div>
      </div>
    </header>

    <div v-if="error" class="alert">{{ error }}</div>
    <div v-if="notice" class="notice">{{ notice }}</div>

    <nav class="tabs">
      <button :class="{ active: tab === 'items' }" @click="openTab('items')">特藏资源</button>
      <button v-if="auth.isAdmin" :class="{ active: tab === 'manage' }" @click="openTab('manage')">资源管理</button>
      <button :class="{ active: tab === 'graph' }" @click="openTab('graph')">知识图谱</button>
      <button :class="{ active: tab === 'curation' }" @click="openTab('curation')">AI 虚拟策展</button>
    </nav>

    <!-- ---------------- 特藏资源 ---------------- -->
    <section v-if="tab === 'items'" class="panel">
      <div class="filters">
        <input v-model="keyword" placeholder="按题名 / 责任者 / 年代检索" @keyup.enter="applyFilters" />
        <select v-model="typeFilter" @change="applyFilters">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <button class="btn" @click="applyFilters">检索</button>
      </div>

      <div class="semantic">
        <input
          v-model="semanticQuery"
          placeholder="语义检索：例如「和闽南移民有关的资料」"
          @keyup.enter="runSemantic"
        />
        <button class="btn ghost" @click="runSemantic">语义检索</button>
      </div>

      <div v-if="semanticHits.length" class="semantic-hits">
        <h4>语义检索结果</h4>
        <div v-for="hit in semanticHits" :key="hit.item_id" class="hit">
          <span class="badge">{{ categoryLabel(hit.collection_type) || '特藏资料' }}</span>
          <strong>{{ hit.title }}</strong>
          <span v-if="hit.score != null" class="score">相似度 {{ hit.score }}</span>
          <p>{{ hit.snippet }}</p>
        </div>
      </div>

      <p v-if="loading" class="muted">加载中…</p>
      <p v-else-if="!items.length" class="muted">
        暂无特藏资料。管理员可通过「导入」录入公众号文章或直接粘贴正文。
      </p>

      <div v-else class="item-grid">
        <article
          v-for="item in items"
          :key="item.id"
          class="item-card clickable"
          title="点击查看完整档案"
          @click="openDetail(item)"
        >
          <span class="badge" :style="{ background: colorOf(item.collection_type) }">
            {{ item.collection_type_label }}
          </span>
          <h3>{{ item.title }}</h3>
          <p class="meta">
            <span v-if="item.creator">{{ item.creator }}</span>
            <span v-if="item.era">· {{ item.era }}</span>
            <span v-if="item.carrier">· {{ item.carrier }}</span>
          </p>

          <!-- 学人档案：把最有用的两个数字从一段描述里提出来 -->
          <p v-if="paperCountOf(item)" class="highlights">
            <span class="hl"
              ><b>{{ paperCountOf(item) }}</b> 篇论文</span
            >
            <span v-if="yearRangeOf(item)" class="hl">{{ yearRangeOf(item) }}</span>
          </p>
          <p v-if="orgsOf(item).length" class="orgs">
            <span v-for="org in orgsOf(item)" :key="org" class="org-chip">{{ org }}</span>
          </p>
          <p v-if="!paperCountOf(item)" class="desc">
            {{ (item.description || item.content || '').slice(0, 120) }}
          </p>
          <footer>
            <span class="tag">{{ item.triple_count }} 条关系</span>
            <span v-if="!item.is_vectorized" class="tag warn">未索引</span>
          </footer>
        </article>
      </div>

      <div v-if="total > 8" class="pager">
        <select :value="size" class="page-size" @change="changeSize($event.target.value)">
          <option :value="12">12 条/页</option>
          <option :value="24">24 条/页</option>
          <option :value="48">48 条/页</option>
        </select>
        <button :disabled="page <= 1" @click="goToPage(-1)">上一页</button>
        <span class="jump">
          第
          <input
            :value="page"
            class="page-input"
            type="number"
            min="1"
            :max="totalPages"
            @change="jumpToPage($event.target.value)"
          />
          / {{ totalPages }} 页
        </span>
        <button :disabled="page >= totalPages" @click="goToPage(1)">下一页</button>
        <span class="muted small">共 {{ total }} 条</span>
      </div>
    </section>

    <!-- 管理能力复用现有管理员 CRUD API；普通读者仍只看到公开资源。 -->
    <section v-if="tab === 'manage' && auth.isAdmin" class="panel manage-panel">
      <div class="manage-heading">
        <div>
          <h2>{{ editingItemId ? '编辑特藏资源' : '新增特藏资源' }}</h2>
          <p class="muted small">保存后会同步重建该条目的向量索引；来源 URL 可留空。</p>
        </div>
        <button class="btn btn-secondary" type="button" @click="startCreateResource">新建资源</button>
      </div>
      <form class="resource-form" @submit.prevent="saveResource">
        <label>题名 *<input v-model="resourceForm.title" required maxlength="200" /></label>
        <label>
          类别
          <select v-model="resourceForm.collection_type">
            <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
          </select>
        </label>
        <label>责任者<input v-model="resourceForm.creator" maxlength="120" /></label>
        <label>年代<input v-model="resourceForm.era" maxlength="60" /></label>
        <label>语言<input v-model="resourceForm.language" maxlength="40" /></label>
        <label>载体<input v-model="resourceForm.carrier" maxlength="40" /></label>
        <label class="wide">来源 URL<input v-model="resourceForm.source_url" maxlength="500" type="url" /></label>
        <label class="wide">关键词（用逗号分隔）<input v-model="resourceForm.keywords" /></label>
        <label class="wide">简介<textarea v-model="resourceForm.description" rows="3" /></label>
        <label class="wide">正文<textarea v-model="resourceForm.content" rows="8" /></label>
        <div class="form-actions wide">
          <button class="btn" type="submit" :disabled="savingItem">
            {{ savingItem ? '保存中…' : editingItemId ? '保存修改' : '创建资源' }}
          </button>
          <button class="btn btn-secondary" type="button" @click="startCreateResource">清空表单</button>
        </div>
      </form>
      <h3>现有资源（{{ total }}）</h3>
      <div class="filters">
        <input v-model="keyword" placeholder="按题名 / 责任者 / 年代检索" @keyup.enter="applyFilters" />
        <select v-model="typeFilter" @change="applyFilters">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <button class="btn" type="button" @click="applyFilters">检索</button>
      </div>
      <div class="manage-list">
        <div v-for="item in items" :key="item.id" class="manage-row">
          <div>
            <strong>{{ item.title }}</strong>
            <p class="muted small">
              {{ item.collection_type_label }} · {{ item.creator || '未填写责任者' }} ·
              {{ item.is_vectorized ? '已索引' : '未索引' }}
            </p>
          </div>
          <div class="row-actions">
            <button class="btn btn-secondary btn-sm" type="button" @click="startEditResource(item)">编辑</button>
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              :disabled="extractingItemId === item.id"
              @click="extractResource(item)"
            >{{ extractingItemId === item.id ? '抽取中…' : '抽取关系' }}</button>
            <button class="btn btn-danger btn-sm" type="button" @click="removeResource(item)">删除</button>
          </div>
        </div>
        <p v-if="!items.length" class="muted">没有匹配的资源。</p>
      </div>
      <div class="pagination">
        <button class="btn btn-secondary btn-sm" :disabled="page <= 1" @click="goToPage(-1)">上一页</button>
        <span>第 {{ page }} / {{ totalPages }} 页</span>
        <button class="btn btn-secondary btn-sm" :disabled="page >= totalPages" @click="goToPage(1)">下一页</button>
      </div>
    </section>

    <!-- ---------------- 知识图谱 ---------------- -->
    <section v-if="tab === 'graph'" class="panel">
      <div class="filters">
        <select v-model="typeFilter" @change="loadGraph">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <select v-model="predicateFilter" @change="loadGraph">
          <option value="">全部关系类型</option>
          <option v-for="p in predicateOptions" :key="p.predicate" :value="p.predicate">
            {{ p.predicate }}（{{ p.count.toLocaleString() }}）
          </option>
        </select>
        <input
          v-model="subjectFilter"
          class="subject-input"
          type="search"
          placeholder="聚焦某个学者 / 机构（回车）"
          @keyup.enter="loadGraph"
        />
        <select v-model.number="edgeLimit" @change="loadGraph">
          <option :value="100">100 条边</option>
          <option :value="300">300 条边</option>
          <option :value="600">600 条边</option>
          <option :value="1000">1000 条边</option>
        </select>
        <button class="btn" @click="loadGraph">刷新图谱</button>
        <button v-if="auth.isAdmin" class="btn ghost" @click="rebuildAll">重新抽取关系</button>
      </div>

      <p class="muted small">仅展示从特藏正文中抽取的<b>显式关系</b>。点击一条连线可查看它在原文中的依据。</p>
      <p v-if="graph.triple_count" class="muted small">
        当前筛选显示 <b>{{ graph.edges.length }}</b> 条关系 / <b>{{ graph.nodes.length }}</b> 个节点，共
        <b>{{ graph.triple_count.toLocaleString() }}</b> 条。
        <!-- 40 万条边不可能一次渲染完，所以筛选是主要手段而不是可选项 -->
        关系总数远超可渲染上限，请用<b>关系类型</b>或<b>聚焦实体</b>缩小范围。
      </p>

      <div v-if="!graph.nodes.length" class="muted">
        暂无关系数据。请先录入特藏资料，再点击「重新抽取关系」。
      </div>

      <!--
        有数据时的整个分支放在 <template v-else> 里。

        早先这里是「entry 一个 v-if、GraphCanvas 一个 v-else」，中间插进 entry 之后，
        **GraphCanvas 的 v-else 配对到了 entry 上**：有数据时 entry 显示、画布被隐藏，
        没数据时反而画布渲染。条件整个反了，而构建与 SSR 都发现不了。
        用显式的 <template v-else> 包住整段，后续再往里插东西也不会悄悄偷走配对。
      -->
      <template v-else>
        <!--
          先给一个起点。原来直接甩一张图出来，读者不知道从哪下手 ——
          默认子图本就是「关联度最高的若干实体」，列出来点一个就展开。
        -->
        <div v-if="graphStats" class="entry">
          <span class="entry-label">从这里开始：</span>
          <button
            v-for="subject in graphStats.top_subjects.slice(0, 8)"
            :key="subject.name"
            class="entry-chip"
            :class="{ active: subjectFilter === subject.name }"
            @click="focusSubject(subject.name)"
          >
            {{ subject.name }}<em>{{ subject.count }}</em>
          </button>
          <button v-if="subjectFilter" class="btn btn-secondary btn-sm" @click="clearSubject">
            清除聚焦
          </button>
        </div>

        <GraphCanvas
          :nodes="graph.nodes"
          :edges="graph.edges"
          :focus-node-id="focusNodeId"
          @select-node="openDetailByName"
        />
      </template>
    </section>

    <ItemDetailDrawer :item-id="detailItemId" @close="closeDetail" @focus-in-graph="focusInGraph" />

    <!-- ---------------- 虚拟策展 ---------------- -->
    <section v-if="tab === 'curation'" class="panel">
      <div class="filters">
        <input v-model="curationTheme" placeholder="策展主题（可留空，由 AI 从藏品中提炼）" />
        <select v-model="curationType">
          <option value="">全部类别</option>
          <option v-for="t in types" :key="t.value" :value="t.value">{{ t.label }}</option>
        </select>
        <button class="btn" :disabled="loading" @click="makeExhibition">
          {{ loading ? '生成中…' : '生成展线' }}
        </button>
      </div>
      <p class="muted small">
        策展由大模型基于<b>真实藏品清单</b>生成；模型只能引用清单内的藏品编号，虚构条目会被丢弃。
      </p>

      <div class="curation-body">
        <aside class="exhibition-list">
          <h4>已有展线</h4>
          <p v-if="!exhibitions.length" class="muted small">还没有展线。</p>
          <button
            v-for="ex in exhibitions"
            :key="ex.id"
            :class="{ active: activeExhibition && activeExhibition.id === ex.id }"
            @click="openExhibition(ex.id)"
          >
            {{ ex.title }}
          </button>
        </aside>

        <div v-if="activeExhibition" class="exhibition">
          <h2>{{ activeExhibition.title }}</h2>
          <p class="theme">{{ activeExhibition.theme }}</p>
          <p class="narrative">{{ activeExhibition.narrative }}</p>

          <h4>参观动线</h4>
          <ol class="stops">
            <li v-for="stop in activeExhibition.stops" :key="stop.order">
              <div class="stop-head">
                <span class="badge">{{ stop.collection_type_label || '特藏' }}</span>
                <strong>{{ stop.title || stop.item_title }}</strong>
              </div>
              <p class="muted small">
                {{ stop.item_title }}
                <template v-if="stop.creator"> · {{ stop.creator }}</template>
                <template v-if="stop.era"> · {{ stop.era }}</template>
              </p>
              <p>{{ stop.caption }}</p>
              <!--
                展线原本是个死胡同：只显示题名与说明，没法从「这条展线提到了这位学者」
                走到学者的档案，也看不到他在知识图谱里的位置。
              -->
              <div class="stop-actions">
                <button
                  v-if="stop.collection_type === 'hongshu'"
                  class="btn btn-secondary btn-sm"
                  @click="openStopProfile(stop)"
                >
                  <AppIcon name="user" :size="13" /> 查看学者档案
                </button>
                <button v-if="stop.creator" class="btn btn-secondary btn-sm" @click="openStopInGraph(stop)">
                  <AppIcon name="target" :size="13" /> 在图谱中查看
                </button>
              </div>
            </li>
          </ol>
        </div>
        <p v-else class="muted">选择左侧展线，或生成一条新的。</p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.special-view {
  padding: var(--space-6);
  max-width: 1200px;
  margin: 0 auto;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
}
.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-1);
}
.sub {
  color: var(--color-text-muted);
  margin: 0;
  font-size: var(--text-sm);
}
.stats {
  display: flex;
  gap: var(--space-4);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.stats strong {
  color: var(--color-primary);
  font-size: var(--text-lg);
}
.tabs {
  display: flex;
  gap: var(--space-2);
  border-bottom: 1px solid var(--color-border);
  margin-bottom: var(--space-4);
}
.tabs button {
  background: none;
  border: none;
  padding: var(--space-2) var(--space-4);
  cursor: pointer;
  color: var(--color-text-muted);
  border-bottom: 2px solid transparent;
}
.tabs button.active {
  color: var(--color-primary);
  border-bottom-color: var(--color-primary);
  font-weight: 600;
}
.filters,
.semantic {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}
.filters input,
.semantic input {
  flex: 1;
  min-width: 200px;
}
input,
select {
  padding: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
}
.btn {
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-md);
  border: 1px solid var(--color-primary);
  background: var(--color-primary);
  color: #fff;
  cursor: pointer;
}
.btn.ghost {
  background: transparent;
  color: var(--color-primary);
}
.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.item-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: var(--space-4);
}
.manage-heading,
.manage-row,
.row-actions,
.form-actions,
.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.manage-heading { margin-bottom: var(--space-4); }
.manage-heading h2 { margin: 0 0 var(--space-1); }
.manage-list { border-top: 1px solid var(--color-border); }
.manage-row { padding: var(--space-3) 0; border-bottom: 1px solid var(--color-border); }
.manage-row p { margin: var(--space-1) 0 0; }
.resource-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); margin-bottom: var(--space-5); }
.resource-form label { display: grid; gap: var(--space-1); font-size: var(--text-sm); color: var(--color-text-secondary); }
.resource-form input,
.resource-form textarea,
.resource-form select { width: 100%; font: inherit; }
.resource-form textarea { resize: vertical; }
.resource-form .wide { grid-column: 1 / -1; }
.form-actions { justify-content: flex-start; }
.pagination { justify-content: center; padding: var(--space-4) 0; }
.btn-danger { border-color: var(--color-danger, #c0392b); background: var(--color-danger, #c0392b); color: #fff; }
@media (max-width: 640px) {
  .resource-form { grid-template-columns: 1fr; }
  .resource-form .wide { grid-column: auto; }
  .manage-row { align-items: flex-start; }
}
/* ---- 图谱入口：给读者一个明确的起点 ---- */
.entry {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--color-surface);
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-md);
}
.entry-label {
  font-size: 12.5px;
  color: var(--color-text-muted);
  margin-right: 2px;
}
.entry-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  font-size: 12.5px;
  background: var(--color-bg);
  border: 1px solid var(--color-border-light);
  border-radius: 13px;
  cursor: pointer;
  color: var(--color-text-secondary);
}
.entry-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}
.entry-chip.active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: #fff;
}
.entry-chip em {
  font-style: normal;
  font-size: 11px;
  opacity: 0.72;
}

/* ---- 分页：869 页必须能跳 ---- */
.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-4);
  font-size: 13px;
}
.page-size {
  padding: 5px 8px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  font-size: 12.5px;
}
.jump {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--color-text-secondary);
}
.page-input {
  width: 62px;
  padding: 5px 7px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  text-align: center;
  font-size: 12.5px;
}

/* ---- 学人卡片：把论文数与单位提出来 ---- */
.highlights {
  display: flex;
  gap: var(--space-2);
  margin: 0 0 6px;
}
.hl {
  font-size: 12px;
  color: var(--color-text-secondary);
  background: var(--color-bg);
  border-radius: 10px;
  padding: 2px 9px;
}
.hl b {
  color: var(--color-primary);
  font-size: 13px;
}
.orgs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin: 0;
}
.org-chip {
  font-size: 11.5px;
  color: var(--color-text-muted);
  border: 1px solid var(--color-border-light);
  border-radius: 9px;
  padding: 1px 7px;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stop-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.head-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}

.admin-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.indexed-ok {
  font-size: 12px;
  color: var(--color-success);
}

.unindexed {
  font-size: 12px;
  color: var(--color-warning);
  align-self: center;
}

.notice {
  padding: var(--space-3);
  margin-bottom: var(--space-3);
  background: var(--color-bg);
  border-left: 3px solid var(--color-success);
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.item-card.clickable {
  cursor: pointer;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
}
.item-card.clickable:hover {
  border-color: var(--color-primary);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.07);
}
.item-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  background: var(--color-surface);
}
.item-card h3 {
  margin: var(--space-2) 0;
  font-size: var(--text-base);
}
.item-card .meta,
.item-card .desc {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  margin: var(--space-1) 0;
}
.item-card footer {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
.badge {
  display: inline-block;
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  background: #6b7280;
  color: #fff;
  font-size: var(--text-xs);
}
.tag {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 1px var(--space-2);
}
.tag.warn {
  color: #b45309;
  border-color: #f59e0b;
}
.graph-wrap {
  display: grid;
  grid-template-columns: 1fr 280px;
  gap: var(--space-4);
}
.graph {
  width: 100%;
  height: auto;
  background: #fafafa;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
}
.graph line {
  stroke: #cbd5e1;
  stroke-width: 1.2;
  cursor: pointer;
}
.graph line.selected {
  stroke: var(--color-primary);
  stroke-width: 2.6;
}
.graph text {
  font-size: 10px;
  fill: var(--color-text);
}
.edge-detail {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  background: var(--color-surface);
}
.edge-detail blockquote {
  margin: var(--space-2) 0;
  padding-left: var(--space-3);
  border-left: 3px solid var(--color-border);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.subjects {
  list-style: none;
  padding: 0;
  font-size: var(--text-sm);
}
.curation-body {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: var(--space-5);
}
.exhibition-list button {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--space-2);
  margin-bottom: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  cursor: pointer;
  color: var(--color-text);
}
.exhibition-list button.active {
  border-color: var(--color-primary);
  color: var(--color-primary);
  font-weight: 600;
}
.stops {
  padding-left: var(--space-5);
}
.stops li {
  margin-bottom: var(--space-4);
}
.stop-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.alert {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  margin-bottom: var(--space-4);
}
.muted {
  color: var(--color-text-muted);
}
.small {
  font-size: var(--text-sm);
}
.pager {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: center;
  margin-top: var(--space-5);
}
.semantic-hits {
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  margin-bottom: var(--space-4);
}
.hit {
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--color-border);
}
.hit p {
  margin: var(--space-1) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.score {
  margin-left: var(--space-2);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}
@media (max-width: 900px) {
  .graph-wrap,
  .curation-body {
    grid-template-columns: 1fr;
  }
}
</style>
