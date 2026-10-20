<script setup>
/**
 * 长期记忆管理页。
 *
 * 从对话页的抽屉里拆出来单独成页，有两个原因：
 *
 * 1) 抽屉挤占对话区。 记忆面板宽 320px，一打开就盖住对话右侧，
 *    而这里展示的是与当前这轮对话无关的长期数据。
 * 2) 这里要做的事比抽屉能承载的多。 除了看，还要能「按借阅记录重新生成」
 *    与「清空全部记忆」—— 两个都会改数据的操作，值得一个说明清楚它们的页面。
 *
 * 数据边界：画像只能来自该登录用户自己的行为（借阅、对话记忆、推荐反馈）。
 * 开放数据里的读者标识是匿名占位值，无法与登录用户关联，所以页面里不出现
 * 「你常去的座位区」这类需要关联的结论。
 */
import { computed, onMounted, ref } from 'vue'
import { extractErrorMessage } from '../api/client'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import * as memoryApi from '../api/memory'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { formatDate } from '../utils/format'

const profile = ref(null)
const { loading, error, run } = useAsyncGuard('无法读取长期记忆')
const actionError = ref('')
const actionNote = ref('')
const busy = ref(false)
const showResetConfirm = ref(false)
const showClearRecommendationsConfirm = ref(false)

/** 偏好标签的来源说明。后端 `user_preference_tags.source` 的取值与写入方一一对应。 */
const SOURCE_LABEL = {
  chat: '对话记忆',
  feedback: '推荐反馈',
  borrowing: '借阅派生',
  explicit: '演示指定',
}

const tags = computed(() =>
  [...(profile.value?.tags || [])].sort((a, b) => (b.weight || 0) - (a.weight || 0)),
)

const maxWeight = computed(() => Math.max(1, ...tags.value.map((t) => t.weight || 0)))

const identity = computed(() => {
  const p = profile.value
  if (!p) return []
  return [
    ['姓名', p.full_name || p.username],
    ['院系', p.department],
    ['专业', p.major],
    ['年级', p.grade],
  ].filter(([, v]) => v)
})

/**
 * 后端返回的是「推荐记录」：每条记录里有一组 `books`，不是单本书的 `book_title`。
 * 直接按 `book_title` 取会全部落到「未记录书名」。这里把最近记录里的书目摊平、
 * 按书名去重（最近的记录优先），让面板展示真正推荐过的书，而不是重复的记录行。
 */
const recommendations = computed(() => {
  const seen = new Set()
  const items = []
  for (const record of profile.value?.recent_recommendations || []) {
    const books = Array.isArray(record.books) ? record.books : []
    const titles = books.map((book) => (typeof book === 'string' ? book : book?.title)).filter(Boolean)
    // 兼容早期/反馈兜底记录：它们可能只有 book_title/title，没有 books。
    if (!titles.length && (record.book_title || record.title)) {
      titles.push(record.book_title || record.title)
    }
    for (const rawTitle of titles) {
      const title = String(rawTitle).trim()
      if (!title || seen.has(title)) continue
      seen.add(title)
      items.push({
        id: `${record.created_at || ''}-${title}`,
        title,
        created_at: record.created_at,
        accepted: record.accepted,
      })
      if (items.length >= 10) return items
    }
  }
  return items
})

async function load() {
  const data = await run(() => memoryApi.getProfile())
  if (data) profile.value = data
}

async function rebuild() {
  busy.value = true
  actionError.value = ''
  actionNote.value = ''
  try {
    const result = await memoryApi.rebuildMemory()
    const count = result.tags?.length || 0
    const skipped = result.skipped?.length || 0
    actionNote.value = result.borrowings
      ? `已按 ${result.borrowings} 条借阅记录重建：写入 ${count} 个标签${
          skipped ? `，跳过 ${skipped} 个已由其它来源记录的标签` : ''
        }。`
      : '这个账号还没有借阅记录，没有可派生的偏好标签。'
    await load()
  } catch (e) {
    actionError.value = extractErrorMessage(e, '重建失败')
  } finally {
    busy.value = false
  }
}

async function confirmClearRecommendations() {
  showClearRecommendationsConfirm.value = false
  busy.value = true
  actionError.value = ''
  actionNote.value = ''
  try {
    const result = await memoryApi.clearRecommendations()
    const deleted = Number(result?.deleted || 0)
    actionNote.value = deleted ? `已清除 ${deleted} 条推荐记录。` : '没有可清除的推荐记录。'
    await load()
  } catch (e) {
    actionError.value = extractErrorMessage(e, '清除推荐记录失败')
  } finally {
    busy.value = false
  }
}

async function confirmReset() {
  showResetConfirm.value = false
  busy.value = true
  actionError.value = ''
  actionNote.value = ''
  try {
    await memoryApi.resetMemory()
    actionNote.value = '长期记忆已全部清空。之后的对话会重新开始积累。'
    await load()
  } catch (e) {
    actionError.value = extractErrorMessage(e, '清空失败')
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div>
        <h1>长期记忆</h1>
        <p class="muted">
          助手跨会话记住的偏好与借阅特征。它只由<strong>你自己的行为</strong>产生：
          借阅记录、对话里明确表达的偏好、以及你对推荐结果的反馈。
        </p>
      </div>
      <div class="head-actions">
        <button class="btn btn-ghost" type="button" :disabled="busy" @click="rebuild">
          <AppIcon name="refresh-cw" :size="15" />
          按借阅记录重新生成
        </button>
        <button class="btn btn-ghost danger" type="button" :disabled="busy" @click="showResetConfirm = true">
          <AppIcon name="trash2" :size="15" />
          清空全部记忆
        </button>
      </div>
    </header>

    <p v-if="actionNote" class="note">{{ actionNote }}</p>
    <p v-if="actionError" class="error" role="alert">{{ actionError }}</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <p v-if="loading" class="muted">加载中…</p>

    <template v-else-if="profile">
      <section class="panel">
        <h2>读者画像</h2>
        <dl v-if="identity.length" class="facts">
          <div v-for="[label, value] in identity" :key="label">
            <dt>{{ label }}</dt>
            <dd>{{ value }}</dd>
          </div>
        </dl>
        <p v-else class="muted small">
          账号里还没有院系 / 专业 / 年级信息，可以在管理员端补齐，或在对话里直接告诉助手。
        </p>
      </section>

      <section class="panel">
        <h2>
          偏好标签
          <span v-if="tags.length" class="count">{{ tags.length }}</span>
        </h2>
        <p v-if="!tags.length" class="muted small">
          还没有偏好标签。可以从借阅记录派生，或在对话里告诉助手你的兴趣。
        </p>
        <ul v-else class="tag-list">
          <li v-for="t in tags" :key="t.tag" class="tag-row">
            <span class="tag-name">{{ t.tag }}</span>
            <span class="tag-source" :data-source="t.source">{{ SOURCE_LABEL[t.source] || t.source }}</span>
            <span class="tag-bar" aria-hidden="true">
              <span class="tag-bar-fill" :style="{ width: (t.weight / maxWeight) * 100 + '%' }"></span>
            </span>
            <span class="tag-weight">权重 {{ t.weight }}</span>
          </li>
        </ul>
      </section>

      <section class="panel">
        <h2>借阅分类</h2>
        <p v-if="!profile.borrowing_categories?.length" class="muted small">
          没有借阅记录，因此没有可派生的分类偏好。
        </p>
        <div v-else class="chips">
          <span v-for="c in profile.borrowing_categories" :key="c" class="mv-chip">{{ c }}</span>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>
            最近推荐
            <span v-if="recommendations.length" class="count">{{ recommendations.length }}</span>
          </h2>
          <button
            v-if="recommendations.length"
            type="button"
            class="clear-records"
            :disabled="busy"
            @click="showClearRecommendationsConfirm = true"
          >
            <AppIcon name="trash2" :size="13" />
            清除记录
          </button>
        </div>
        <p v-if="!recommendations.length" class="muted small">还没有推荐记录。</p>
        <ul v-else class="rec-list">
          <li v-for="(r, i) in recommendations" :key="r.id || i">
            <span class="rec-title">{{ r.title }}</span>
            <span v-if="r.created_at" class="muted small">{{ formatDate(r.created_at) }}</span>
          </li>
        </ul>
      </section>
    </template>

    <ConfirmDialog
      :show="showClearRecommendationsConfirm"
      title="清除推荐记录"
      message="将删除你的全部推荐与推荐反馈记录；偏好标签、对话历史和借阅记录不受影响。"
      @confirm="confirmClearRecommendations"
      @cancel="showClearRecommendationsConfirm = false"
    />

    <ConfirmDialog
      :show="showResetConfirm"
      title="清空全部记忆"
      message="将删除全部偏好标签与记忆条目，且不可撤销。对话历史不受影响。"
      @confirm="confirmReset"
      @cancel="showResetConfirm = false"
    />
  </div>
</template>

<style scoped>
.page {
  max-width: var(--content-max);
  margin: 0 auto;
  padding: var(--space-6);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.page-head h1 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-xl);
}

.page-head p {
  margin: 0;
  max-width: 62ch;
  line-height: 1.7;
}

.head-actions {
  display: flex;
  gap: var(--space-2);
  flex-shrink: 0;
}

.btn.danger {
  color: var(--color-error);
}

.btn.danger:hover:not(:disabled) {
  background: var(--color-error-bg);
}

.note,
.error {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
}

.note {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.error {
  background: var(--color-error-bg);
  color: var(--color-error);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.panel .panel-head h2 {
  margin: 0;
}

.clear-records {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.clear-records:hover:not(:disabled) {
  background: var(--color-bg-subtle);
  color: var(--color-error);
}

.clear-records:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.panel h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 0 var(--space-3);
  font-size: var(--text-base);
}

.count {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: 500;
}

.facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  margin: 0;
}

.facts dt {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.facts dd {
  margin: 2px 0 0;
  font-size: var(--text-sm);
}

.tag-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.tag-row {
  display: grid;
  grid-template-columns: minmax(6em, 12em) auto 1fr auto;
  align-items: center;
  gap: var(--space-3);
  font-size: var(--text-sm);
}

.tag-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tag-source {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}

/* 借阅派生用主色标出：它是「重新生成」会替换的那一类 */
.tag-source[data-source='borrowing'] {
  background: var(--color-primary-light);
  color: var(--color-primary);
}

.tag-bar {
  height: 6px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  overflow: hidden;
}

.tag-bar-fill {
  display: block;
  height: 100%;
  border-radius: var(--radius-full);
  background: var(--color-primary);
}

.tag-weight {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

/* 记忆标签是无色描边片，与共享的软底圆片 `.chip`（style.css）形状不同，
   用本页自己的名字，避免继承它的软底色。 */
.mv-chip {
  padding: 4px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  font-size: var(--text-sm);
}

.rec-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.rec-list li {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  font-size: var(--text-sm);
}

.rec-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 767px) {
  .page {
    padding: var(--space-4);
  }

  .tag-row {
    grid-template-columns: 1fr auto;
    row-gap: 2px;
  }

  .tag-bar {
    grid-column: 1 / -1;
  }
}
</style>
