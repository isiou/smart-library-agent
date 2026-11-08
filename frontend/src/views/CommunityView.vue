<script setup>
/**
 * 兴趣图谱与学习社群（Tier 1.2）
 *
 * 赛题方向「（四）1 AI 驱动的学习社群构建」：兴趣图谱、社群智能匹配、学习伙伴撮合。
 *
 * 数据来源全部是库里已有的东西——偏好标签、借阅类目、历史检索词——用现成的
 * bge-m3 向量化后做余弦相似度。没有新增模型或向量库。
 */
import { onMounted, ref } from 'vue'
import * as api from '../api/community'
import { extractErrorMessage } from '../api/client'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { useBackgroundTask } from '../composables/useBackgroundTask'
import { useAuthStore } from '../stores/auth'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import TaskStatus from '../components/common/TaskStatus.vue'
import InterestGraphPanel from '../components/community/InterestGraphPanel.vue'
import { interestTermLabel } from '../utils/displayLabels'

const auth = useAuthStore()

const me = ref(null)
const profileMissing = ref(false)
const matches = ref([])
const myCommunities = ref([])
const embedded = ref(true)
const allCommunities = ref([])

const graph = ref({ nodes: [], edges: [] })
const showGraph = ref(false)
const graphLoading = ref(false)

const { loading, error, run } = useAsyncGuard('操作失败')
const recomputeTask = useBackgroundTask()
const { elapsed: recomputeElapsed, statusLabel: recomputeStatusLabel } = recomputeTask

async function loadMine() {
  const data = await run(
    async () => {
      try {
        return await api.getMyMatches(8)
      } catch (e) {
        // 404 是「尚未生成画像」的正常空态，不是错误；直接把英文 detail 摆出来
        // 只会让读者以为系统坏了。
        if (e?.response?.status === 404) {
          profileMissing.value = true
          return null
        }
        throw e
      }
    },
    { latest: true },
  )
  if (data) {
    profileMissing.value = false
    me.value = data.me
    matches.value = data.matches || []
    myCommunities.value = data.communities || []
    embedded.value = data.embedded
  }
}

async function loadAll() {
  const data = await run(() => api.listCommunities(), { latest: true })
  if (Array.isArray(data)) allCommunities.value = data
}

/** 图谱是另一块独立数据，不参与重载的先后判定，因此不带 `latest`。 */
async function loadGraph() {
  if (graphLoading.value) return
  graphLoading.value = true
  const data = await run(() => api.getInterestGraph())
  if (data) {
    graph.value = data
    showGraph.value = true
  }
  graphLoading.value = false
}

/** 重新计算社群是长任务：提交后轮询，完成后刷新社群、撮合与图谱。 */
async function recompute() {
  error.value = ''
  await recomputeTask.start(() => api.recomputeCommunities(), {
    onDone: async () => {
      await loadAll()
      await loadMine()
      if (showGraph.value) await loadGraph()
    },
    onError: (err) => {
      error.value = extractErrorMessage(err, '重新计算社群失败')
    },
  })
}

// 重算是全量读者嵌入的昂贵操作（可能数十秒），先确认再触发，期间按钮禁用防连点。
const showRecomputeConfirm = ref(false)

async function handleRecomputeConfirm() {
  showRecomputeConfirm.value = false
  if (recomputeTask.running.value) return
  await recompute()
}

onMounted(async () => {
  await loadMine()
  await loadAll()
})
</script>

<template>
  <div class="community-view">
    <header class="page-head">
      <div>
        <p class="eyebrow">特色服务 · 兴趣图谱</p>
        <h1>学习社群与兴趣图谱</h1>
        <p class="page-subtitle">汇集偏好标签、借阅类目与历史检索，推荐学习伙伴与研读社群</p>
      </div>
      <button
        v-if="auth.isAdmin"
        class="btn ghost"
        :disabled="recomputeTask.running.value"
        @click="showRecomputeConfirm = true"
      >
        {{ recomputeTask.running.value ? '重新计算中…' : '重新计算社群' }}
      </button>
    </header>

    <TaskStatus
      :running="recomputeTask.running.value"
      :status-label="recomputeStatusLabel"
      :elapsed="recomputeElapsed"
    />

    <div v-if="error" class="alert" role="alert">
      {{ error }}
      <button
        class="btn btn-secondary btn-sm"
        type="button"
        @click="
          loadMine();
          loadAll()
        "
      >
        重试
      </button>
    </div>
    <p v-if="loading" class="muted" role="status">正在计算匹配结果…</p>

    <section v-if="profileMissing && !me" class="panel">
      <h2>我的兴趣画像</h2>
      <p class="muted small">尚未生成兴趣画像。多借几本书，或与馆员聊聊阅读偏好，系统会自动积累。</p>
    </section>

    <div v-if="!embedded && me" class="alert warn">
      当前无法使用语义匹配，已改用兴趣标签重合度，结果仅供参考。
    </div>

    <!-- 我的兴趣画像 -->
    <section v-if="me" class="panel">
      <h2>我的兴趣画像</h2>
      <p class="muted small">根据借阅记录、对话偏好与荐书关键词生成</p>
      <div class="chips">
        <span v-for="term in me.terms" :key="term" class="chip">
          {{ interestTermLabel(term) }}
        </span>
        <span v-if="!me.terms.length" class="muted small">暂无兴趣数据</span>
      </div>
    </section>

    <!-- 学习伙伴撮合 -->
    <section class="panel">
      <h2>学习伙伴推荐</h2>
      <p class="muted small">按兴趣向量相似度排序；共同标签仅作参考。</p>
      <p v-if="!matches.length" class="muted">暂未找到兴趣相近的读者</p>
      <ul v-else class="peer-list">
        <li v-for="peer in matches" :key="peer.user_id">
          <div class="peer-main">
            <strong>{{ peer.display_name }}</strong>
            <span class="muted small">
              {{ [peer.department, peer.major].filter(Boolean).join(' · ') || '未填写院系' }}
            </span>
          </div>
          <div class="peer-shared">
            <span v-for="tag in peer.shared_interests" :key="tag" class="chip small">
              {{ interestTermLabel(tag) }}
            </span>
            <span v-if="!peer.shared_interests.length" class="muted small">无共同标签</span>
          </div>
          <div
            class="affinity"
            :aria-label="`与 ${peer.display_name} 的兴趣相似度 ${Math.round(peer.similarity * 100)}%`"
          >
            <div class="bar"><i :style="{ width: `${Math.round(peer.similarity * 100)}%` }"></i></div>
            <span class="muted small affinity-value"> 相似度 {{ Math.round(peer.similarity * 100) }}% </span>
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
            <span v-for="k in c.keywords" :key="k" class="chip small">
              {{ interestTermLabel(k) }}
            </span>
          </div>
        </article>
      </div>
    </section>

    <!-- 全部社群 -->
    <section class="panel">
      <h2>
        全部研读社群 <span class="muted small">（共 {{ allCommunities.length }} 个）</span>
      </h2>
      <p v-if="!allCommunities.length" class="muted">暂无研读社群，至少两名读者有共同兴趣后生成</p>
      <div v-else class="community-grid">
        <article v-for="c in allCommunities" :key="c.theme" class="community-card">
          <h3>{{ c.name }}</h3>
          <p class="muted small">{{ c.member_count }} 位成员</p>
          <ul v-if="c.members.length" class="member-list">
            <li v-for="m in c.members.slice(0, 6)" :key="m.user_id">
              {{ m.display_name }}
              <span class="muted small">{{ Math.round(m.affinity * 100) }}%</span>
            </li>
          </ul>
          <p v-else class="muted small">成员名单仅本社群可见</p>
        </article>
      </div>
    </section>

    <!-- 兴趣图谱分析 -->
    <section v-if="auth.isAdmin" class="panel">
      <h2>兴趣图谱分析</h2>
      <button v-if="!showGraph" class="btn" :disabled="graphLoading" @click="loadGraph">
        {{ graphLoading ? '加载中…' : '加载兴趣分析' }}
      </button>
      <div v-else-if="!graph.nodes.length" class="muted">暂无图谱数据</div>
      <InterestGraphPanel v-else :graph="graph" />
    </section>

    <ConfirmDialog
      :show="showRecomputeConfirm"
      title="重新计算社群"
      message="将按全部读者的偏好标签与借阅类目重新计算画像与社群，数据量较大时可能需要数十秒。现在开始吗？"
      @confirm="handleRecomputeConfirm"
      @cancel="showRecomputeConfirm = false"
    />
  </div>
</template>

<style scoped>
.community-view {
  padding: var(--space-6);
  max-width: var(--content-max);
  margin: 0 auto;
}

.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-5);
}

.page-head > div {
  min-width: 0;
}

.page-head h1 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-1);
}

.panel h2 {
  margin: 0 0 var(--space-3);
  font-size: var(--text-lg);
}

/* 兴趣圆片（`.chip` / `.chip.small`）只在 style.css 定义一处，本页不再重定义。 */
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.peer-list {
  list-style: none;
  padding: 0;
  margin: 0;
}

.peer-list li {
  display: grid;
  grid-template-columns: 1.1fr 1.6fr 168px;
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

.affinity-value {
  white-space: nowrap;
}

.bar {
  flex: 1;
  height: 6px;
  border-radius: var(--radius-xs);
  background: var(--color-border);
  overflow: hidden;
}

.bar i {
  display: block;
  height: 100%;
  background: var(--color-primary-strong);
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

.alert {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--color-error-bg);
  border: 1px solid var(--color-error);
  color: var(--color-error-text);
  margin-bottom: var(--space-4);
}

.alert.warn {
  background: var(--color-warning-bg);
  border-color: var(--color-warning-text);
  color: var(--color-warning-text);
}

@media (max-width: 767px) {
  .community-view {
    padding: var(--space-4);
  }

  .page-head {
    align-items: stretch;
  }

  .page-head .btn {
    width: 100%;
  }

  .peer-list li {
    grid-template-columns: 1fr;
    gap: var(--space-2);
  }

  .affinity {
    max-width: 240px;
  }
}
</style>
