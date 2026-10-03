<script setup>
/**
 * 兴趣图谱与学习社群（Tier 1.2）
 *
 * 赛题方向「（四）1 AI 驱动的学习社群构建」：兴趣图谱、社群智能匹配、学习伙伴撮合。
 *
 * 数据来源全部是库里已有的东西——偏好标签、借阅类目、历史检索词——用现成的
 * bge-m3 向量化后做余弦相似度。没有新增模型或向量库。
 */
import { computed, onMounted, ref } from 'vue'
import * as api from '../api/community'
import { useAuthStore } from '../stores/auth'
import AppIcon from '../components/common/AppIcon.vue'

const auth = useAuthStore()

const loading = ref(false)
const error = ref('')
const me = ref(null)
const matches = ref([])
const myCommunities = ref([])
const embedded = ref(true)
const allCommunities = ref([])

const graph = ref({ nodes: [], edges: [] })
const showGraph = ref(false)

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

async function loadMine() {
  const data = await guard(() => api.getMyMatches(8))
  if (data) {
    me.value = data.me
    matches.value = data.matches || []
    myCommunities.value = data.communities || []
    embedded.value = data.embedded
  }
}

async function loadAll() {
  const data = await guard(() => api.listCommunities())
  if (Array.isArray(data)) allCommunities.value = data
}

async function loadGraph() {
  const data = await guard(() => api.getInterestGraph())
  if (data) {
    graph.value = data
    showGraph.value = true
    layout()
  }
}

async function recompute() {
  await guard(() => api.recomputeCommunities())
  await loadAll()
  await loadMine()
}

// ---------------- 布局（与特藏图谱同思路：确定性环形种子 + 力导向迭代） ----------------
const WIDTH = 900
const HEIGHT = 500
const positions = ref({})

function layout() {
  const nodes = graph.value.nodes || []
  if (!nodes.length) {
    positions.value = {}
    return
  }
  const cx = WIDTH / 2
  const cy = HEIGHT / 2
  const pos = {}

  const readers = nodes.filter((n) => n.kind === 'reader')
  const themes = nodes.filter((n) => n.kind === 'theme')

  readers.forEach((n, i) => {
    const angle = (i / Math.max(readers.length, 1)) * Math.PI * 2
    pos[n.id] = { x: cx + Math.cos(angle) * 120, y: cy + Math.sin(angle) * 120 }
  })
  themes.forEach((n, i) => {
    const angle = (i / Math.max(themes.length, 1)) * Math.PI * 2 + 0.4
    pos[n.id] = { x: cx + Math.cos(angle) * 205, y: cy + Math.sin(angle) * 205 }
  })

  const edges = graph.value.edges || []
  for (let step = 0; step < 240; step += 1) {
    const cooling = 1 - step / 240
    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = pos[nodes[i].id]
        const b = pos[nodes[j].id]
        let dx = b.x - a.x
        let dy = b.y - a.y
        let dist = Math.sqrt(dx * dx + dy * dy)
        if (dist < 0.01) {
          dx = 0.5
          dy = 0.5
          dist = 1
        }
        const force = (11000 / (dist * dist)) * cooling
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
      const force = (dist - 80) * 0.014 * cooling
      const fx = (dx / dist) * force
      const fy = (dy / dist) * force
      a.x += fx
      a.y += fy
      b.x -= fx
      b.y -= fy
    })
    nodes.forEach((n) => {
      const p = pos[n.id]
      p.x += (cx - p.x) * 0.005 * cooling
      p.y += (cy - p.y) * 0.005 * cooling
      p.x = Math.min(Math.max(p.x, 26), WIDTH - 26)
      p.y = Math.min(Math.max(p.y, 26), HEIGHT - 26)
    })
  }
  positions.value = pos
}

const drawnNodes = computed(() =>
  (graph.value.nodes || [])
    .map((n) => {
      const p = positions.value[n.id]
      return p ? { ...n, x: p.x, y: p.y } : null
    })
    .filter(Boolean),
)

const drawnEdges = computed(() =>
  (graph.value.edges || [])
    .map((edge, i) => {
      const a = positions.value[edge.source]
      const b = positions.value[edge.target]
      return a && b ? { ...edge, key: i, x1: a.x, y1: a.y, x2: b.x, y2: b.y } : null
    })
    .filter(Boolean),
)

onMounted(async () => {
  await loadMine()
  await loadAll()
})
</script>

<template>
  <div class="community-view">
    <header class="page-head">
      <div>
        <h1><AppIcon name="user" :size="22" /> 学习社群与兴趣图谱</h1>
        <p class="sub">基于你的偏好标签、借阅类目与历史检索，匹配同好读者并推荐研读社群</p>
      </div>
      <button v-if="auth.isAdmin" class="btn ghost" @click="recompute">重新聚类</button>
    </header>

    <div v-if="error" class="alert">{{ error }}</div>
    <p v-if="loading" class="muted">计算中…</p>

    <div v-if="!embedded && me" class="alert warn">
      嵌入服务当前不可用，匹配已退化为标签重叠度计算，结果仍可用但精度较低。
    </div>

    <!-- 我的兴趣画像 -->
    <section v-if="me" class="panel">
      <h2>我的兴趣画像</h2>
      <p class="muted small">
        画像由以下数据自动构建，无需手动填写；标签来自对话中记录的偏好，
        类目来自借阅记录，关注来自历史荐书检索。
      </p>
      <div class="chips">
        <span v-for="term in me.terms" :key="term" class="chip">{{ term }}</span>
        <span v-if="!me.terms.length" class="muted small">
          暂无兴趣数据——多借几本书或告诉馆员你的阅读偏好即可生成。
        </span>
      </div>
    </section>

    <!-- 学习伙伴撮合 -->
    <section class="panel">
      <h2>学习伙伴撮合</h2>
      <p v-if="!matches.length" class="muted">暂未找到兴趣相近的读者。兴趣数据越多，匹配越准。</p>
      <ul v-else class="peer-list">
        <li v-for="peer in matches" :key="peer.user_id">
          <div class="peer-main">
            <strong>{{ peer.display_name }}</strong>
            <span class="muted small">
              {{ [peer.department, peer.major].filter(Boolean).join(' · ') || '未填写院系' }}
            </span>
          </div>
          <div class="peer-shared">
            <span v-for="tag in peer.shared_interests" :key="tag" class="chip small">{{ tag }}</span>
            <span v-if="!peer.shared_interests.length" class="muted small">无共同标签</span>
          </div>
          <div class="affinity">
            <div class="bar"><i :style="{ width: `${Math.round(peer.similarity * 100)}%` }"></i></div>
            <span class="muted small">{{ Math.round(peer.similarity * 100) }}%</span>
          </div>
        </li>
      </ul>
    </section>

    <!-- 我所在的社群 -->
    <section v-if="myCommunities.length" class="panel">
      <h2>我所在的研读社群</h2>
      <div class="community-grid">
        <article v-for="c in myCommunities" :key="c.theme" class="community-card">
          <h3>{{ c.name }}</h3>
          <p class="muted small">{{ c.member_count }} 位成员 · 主题「{{ c.theme }}」</p>
          <div class="chips">
            <span v-for="k in c.keywords" :key="k" class="chip small">{{ k }}</span>
          </div>
        </article>
      </div>
    </section>

    <!-- 全部社群 -->
    <section class="panel">
      <h2>
        全部研读社群 <span class="muted small">（共 {{ allCommunities.length }} 个）</span>
      </h2>
      <p v-if="!allCommunities.length" class="muted">
        还没有形成社群。社群需要至少两名读者有共同兴趣才会生成。
      </p>
      <div v-else class="community-grid">
        <article v-for="c in allCommunities" :key="c.theme" class="community-card">
          <h3>{{ c.name }}</h3>
          <p class="muted small">{{ c.member_count }} 位成员</p>
          <ul class="member-list">
            <li v-for="m in c.members.slice(0, 6)" :key="m.user_id">
              {{ m.display_name }}
              <span class="muted small">{{ Math.round(m.affinity * 100) }}%</span>
            </li>
          </ul>
        </article>
      </div>
    </section>

    <!-- 兴趣图谱 -->
    <section v-if="auth.isAdmin" class="panel">
      <h2>兴趣图谱</h2>
      <p class="muted small">
        读者与兴趣主题的二分图。连线表示「读者—兴趣」（细线）与「读者—读者」（相似度 ≥ 0.6，粗线）。
        图谱包含所有读者的院系与标签，因此仅管理员可见。
      </p>
      <button v-if="!showGraph" class="btn" @click="loadGraph">加载图谱</button>
      <div v-else-if="!drawnNodes.length" class="muted">暂无图谱数据。</div>
      <svg v-else :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" class="graph">
        <line
          v-for="edge in drawnEdges"
          :key="edge.key"
          :x1="edge.x1"
          :y1="edge.y1"
          :x2="edge.x2"
          :y2="edge.y2"
          :class="{ peer: edge.kind === 'peer' }"
        />
        <g v-for="node in drawnNodes" :key="node.id">
          <circle
            :cx="node.x"
            :cy="node.y"
            :r="node.kind === 'reader' ? 9 : 6 + Math.min(node.size || 0, 5)"
            :fill="node.kind === 'reader' ? '#1565c0' : '#8e44ad'"
          />
          <text :x="node.x" :y="node.y - 13" text-anchor="middle">{{ node.label }}</text>
        </g>
      </svg>
    </section>
  </div>
</template>

<style scoped>
.community-view {
  padding: var(--space-6);
  max-width: 1100px;
  margin: 0 auto;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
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
.panel {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  margin-bottom: var(--space-4);
  background: var(--color-surface);
}
.panel h2 {
  margin: 0 0 var(--space-3);
  font-size: var(--text-lg);
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.chip {
  padding: 2px var(--space-3);
  border-radius: 999px;
  background: var(--color-bg-subtle, #eef2ff);
  color: var(--color-primary);
  font-size: var(--text-sm);
}
.chip.small {
  font-size: var(--text-xs);
  padding: 1px var(--space-2);
}
.peer-list {
  list-style: none;
  padding: 0;
  margin: 0;
}
.peer-list li {
  display: grid;
  grid-template-columns: 1.1fr 1.6fr 140px;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--color-border);
}
.peer-main {
  display: flex;
  flex-direction: column;
}
.peer-shared {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.affinity {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.bar {
  flex: 1;
  height: 6px;
  border-radius: 3px;
  background: var(--color-border);
  overflow: hidden;
}
.bar i {
  display: block;
  height: 100%;
  background: var(--color-primary);
}
.community-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--space-4);
}
.community-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
}
.community-card h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base);
}
.member-list {
  list-style: none;
  padding: 0;
  margin: var(--space-2) 0 0;
  font-size: var(--text-sm);
}
.graph {
  width: 100%;
  height: auto;
  background: var(--color-bg-subtle, #fafafa);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
}
.graph line {
  stroke: #cbd5e1;
  stroke-width: 1;
}
.graph line.peer {
  stroke: #f59e0b;
  stroke-width: 2;
}
.graph text {
  font-size: 10px;
  fill: var(--color-text);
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
.alert {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  margin-bottom: var(--space-4);
}
.alert.warn {
  background: #fffbeb;
  border-color: #fde68a;
  color: #92400e;
}
.muted {
  color: var(--color-text-muted);
}
.small {
  font-size: var(--text-sm);
}
@media (max-width: 800px) {
  .peer-list li {
    grid-template-columns: 1fr;
  }
}
</style>
