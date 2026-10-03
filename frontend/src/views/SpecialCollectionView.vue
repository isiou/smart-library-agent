<script setup>
/**
 * 特藏数字人文（Tier 2.5）
 *
 * 赛题方向「（三）2 数字人文与特藏活化」。三个能力：
 *   1. 特藏整理与检索（结构化 + 语义）
 *   2. 知识图谱可视化（力导向图，可点边查看原文依据）
 *   3. AI 辅助虚拟策展（生成展线，可沿动线浏览）
 *
 * 图谱没有引入 d3/echarts：语料规模不大，自己算一个确定性的环形种子 + 力导向迭代
 * 可以避免为一张图增加 ~200KB 依赖，也让布局完全可控（同一份数据每次渲染一致）。
 */
import { computed, onMounted, ref } from 'vue'
import * as api from '../api/specialCollection'
import { useAuthStore } from '../stores/auth'
import AppIcon from '../components/common/AppIcon.vue'

const auth = useAuthStore()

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
const selectedEdge = ref(null)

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
  page.value += delta
  loadItems()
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
    layout()
  }
}

async function loadGraphStats() {
  const data = await guard(() => api.getGraphStats())
  if (data) graphStats.value = data
}

async function loadExhibitions() {
  const data = await guard(() => api.listExhibitions())
  if (Array.isArray(data)) exhibitions.value = data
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

async function rebuildAll() {
  await guard(() => api.rebuildGraph(typeFilter.value))
  await loadGraph()
  await loadGraphStats()
}

// ---------------- 力导向布局 ----------------
// 确定性实现：先按类型分环放种子位置，再做固定轮数的斥力/引力迭代。
// 不使用随机数，保证同一份数据每次渲染结果一致（演示时可复现）。
const WIDTH = 900
const HEIGHT = 520
const positions = ref({})

function layout() {
  const nodes = graph.value.nodes || []
  if (!nodes.length) {
    positions.value = {}
    return
  }

  const cx = WIDTH / 2
  const cy = HEIGHT / 2

  const byKind = {}
  nodes.forEach((n) => {
    const k = n.kind || 'concept'
    byKind[k] = byKind[k] || []
    byKind[k].push(n)
  })

  const pos = {}
  Object.keys(byKind).forEach((kind, ki) => {
    const group = byKind[kind]
    const radius = 150 + ki * 26
    group.forEach((node, gi) => {
      const angle = (gi / Math.max(group.length, 1)) * Math.PI * 2 + ki * 0.7
      pos[node.id] = {
        x: cx + Math.cos(angle) * radius,
        y: cy + Math.sin(angle) * radius,
      }
    })
  })

  const edges = graph.value.edges || []
  const ITERATIONS = 260
  for (let step = 0; step < ITERATIONS; step += 1) {
    const cooling = 1 - step / ITERATIONS

    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = pos[nodes[i].id]
        const b = pos[nodes[j].id]
        let dx = b.x - a.x
        let dy = b.y - a.y
        let dist = Math.sqrt(dx * dx + dy * dy)
        if (dist < 0.01) {
          // 完全重合时给一个确定性的微小偏移，避免除零
          dx = (i % 3) - 1 || 0.5
          dy = (j % 3) - 1 || 0.5
          dist = 1
        }
        const force = (9000 / (dist * dist)) * cooling
        const fx = (dx / dist) * force
        const fy = (dy / dist) * force
        a.x -= fx
        a.y -= fy
        b.x += fx
        b.y += fy
      }
    }

    edges.forEach((edge) => {
      const a = pos[edge.source]
      const b = pos[edge.target]
      if (!a || !b) return
      const dx = b.x - a.x
      const dy = b.y - a.y
      const dist = Math.sqrt(dx * dx + dy * dy) || 1
      const force = (dist - 90) * 0.012 * cooling
      const fx = (dx / dist) * force
      const fy = (dy / dist) * force
      a.x += fx
      a.y += fy
      b.x -= fx
      b.y -= fy
    })

    nodes.forEach((n) => {
      const p = pos[n.id]
      p.x += (cx - p.x) * 0.006 * cooling
      p.y += (cy - p.y) * 0.006 * cooling
      p.x = Math.min(Math.max(p.x, 30), WIDTH - 30)
      p.y = Math.min(Math.max(p.y, 30), HEIGHT - 30)
    })
  }

  positions.value = pos
}

const drawnEdges = computed(() => {
  const pos = positions.value
  return (graph.value.edges || [])
    .map((edge, i) => {
      const a = pos[edge.source]
      const b = pos[edge.target]
      if (!a || !b) return null
      return { ...edge, key: i, x1: a.x, y1: a.y, x2: b.x, y2: b.y }
    })
    .filter(Boolean)
})

const drawnNodes = computed(() => {
  const pos = positions.value
  return (graph.value.nodes || [])
    .map((n) => {
      const p = pos[n.id]
      return p ? { ...n, x: p.x, y: p.y } : null
    })
    .filter(Boolean)
})

/** Edge labels are prefixed "kind:name" — show just the name. */
function nodeLabel(id) {
  return String(id).split(':').slice(1).join(':') || id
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
      <div v-if="graphStats" class="stats">
        <span
          ><strong>{{ graphStats.items }}</strong> 件特藏</span
        >
        <span
          ><strong>{{ graphStats.triples }}</strong> 条关系</span
        >
      </div>
    </header>

    <div v-if="error" class="alert">{{ error }}</div>

    <nav class="tabs">
      <button :class="{ active: tab === 'items' }" @click="openTab('items')">特藏资源</button>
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
          <span class="badge">{{ hit.collection_type || '特藏' }}</span>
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
        <article v-for="item in items" :key="item.id" class="item-card">
          <span class="badge" :style="{ background: colorOf(item.collection_type) }">
            {{ item.collection_type_label }}
          </span>
          <h3>{{ item.title }}</h3>
          <p class="meta">
            <span v-if="item.creator">{{ item.creator }}</span>
            <span v-if="item.era">· {{ item.era }}</span>
            <span v-if="item.carrier">· {{ item.carrier }}</span>
          </p>
          <p class="desc">{{ (item.description || item.content || '').slice(0, 120) }}</p>
          <footer>
            <span class="tag">{{ item.triple_count }} 条关系</span>
            <span v-if="!item.is_vectorized" class="tag warn">未索引</span>
          </footer>
        </article>
      </div>

      <div v-if="total > size" class="pager">
        <button :disabled="page <= 1" @click="goToPage(-1)">上一页</button>
        <span>{{ page }} / {{ Math.ceil(total / size) }}</span>
        <button :disabled="page * size >= total" @click="goToPage(1)">下一页</button>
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

      <div v-else class="graph-wrap">
        <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" class="graph">
          <line
            v-for="edge in drawnEdges"
            :key="edge.key"
            :x1="edge.x1"
            :y1="edge.y1"
            :x2="edge.x2"
            :y2="edge.y2"
            :class="{ selected: selectedEdge && selectedEdge.key === edge.key }"
            @click="selectedEdge = edge"
          />
          <g v-for="node in drawnNodes" :key="node.id">
            <circle
              :cx="node.x"
              :cy="node.y"
              :r="8 + Math.min(node.degree || 0, 8)"
              :fill="colorOf(node.kind)"
            />
            <text :x="node.x" :y="node.y - 14" text-anchor="middle">{{ node.label }}</text>
          </g>
        </svg>

        <aside class="edge-detail">
          <h4>关系详情</h4>
          <template v-if="selectedEdge">
            <p class="rel">
              <b>{{ nodeLabel(selectedEdge.source) }}</b>
              — {{ selectedEdge.label }} →
              <b>{{ nodeLabel(selectedEdge.target) }}</b>
            </p>
            <p class="muted small">原文依据：</p>
            <blockquote>{{ selectedEdge.evidence || '（未记录原文片段）' }}</blockquote>
          </template>
          <p v-else class="muted small">点击图中的连线查看关系与原文依据。</p>

          <template v-if="graphStats">
            <h4>高频主体</h4>
            <ul class="subjects">
              <li v-for="s in graphStats.top_subjects" :key="s.name">
                {{ s.name }} <span class="muted">{{ s.count }}</span>
              </li>
            </ul>
          </template>
        </aside>
      </div>
    </section>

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
