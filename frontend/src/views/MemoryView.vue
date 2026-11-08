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
import { computed, onMounted, ref, watch } from 'vue'
import { extractErrorMessage } from '../api/client'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import * as memoryApi from '../api/memory'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { useAuthStore } from '../stores/auth'
import { categoryLabel, sourceLabel } from '../utils/displayLabels'
import { barPercent, formatDate } from '../utils/format'

const auth = useAuthStore()
const profile = ref(null)
const { loading, error, run } = useAsyncGuard('无法读取长期记忆')
const actionError = ref('')
const actionNote = ref('')
const busy = ref(false)
const showResetConfirm = ref(false)
const showClearRecommendationsConfirm = ref(false)
const visibility = ref({ profile_visibility: 'peers', show_affiliation: false })
const visibilitySaving = ref(false)
const visibilityError = ref('')
const visibilityNote = ref('')

const tags = computed(() =>
  [...(profile.value?.tags || [])].sort((a, b) => (b.weight || 0) - (a.weight || 0)),
)

const maxWeight = computed(() => Math.max(1, ...tags.value.map((t) => t.weight || 0)))

/** 没有任何可清除的标签或记忆条目时，不展示危险操作面板。推荐记录有自己的清除入口。 */
const hasMemory = computed(() => tags.value.length > 0 || (profile.value?.memory_count || 0) > 0)

// 后端按 Book.category 分组时未过滤 NULL；空分类既不能渲染成胶囊，
// 也不能让“重新生成”按钮误判为有借阅记录。
const borrowingCategories = computed(() => (profile.value?.borrowing_categories || []).filter(Boolean))
const canRebuild = computed(() => borrowingCategories.value.length > 0)

/** 姓名已经在身份卡里展示，这里只列账号资料；缺失项不占位。 */
const identity = computed(() => {
  const p = profile.value
  if (!p) return []
  return [
    ['院系', p.department],
    ['专业', p.major],
    ['年级', p.grade],
  ].filter(([, v]) => v)
})

const initial = computed(() => {
  const name = String(profile.value?.full_name || profile.value?.username || '').trim()
  return name ? Array.from(name)[0].toUpperCase() : '·'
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

function currentOwner() {
  return auth.user?.id || auth.user?.username || ''
}

async function load() {
  const owner = currentOwner()
  const data = await run(() => memoryApi.getProfile(), { latest: true, latestKey: 'profile' })
  // 换号后旧账号的请求仍可能晚到；owner 不一致时直接丢弃，不能把上一位
  // 用户的偏好、推荐记录与院系信息写进当前页面。
  if (!data || owner !== currentOwner()) return
  profile.value = data
  visibility.value = {
    profile_visibility: data.visibility?.profile_visibility || 'peers',
    show_affiliation: Boolean(data.visibility?.show_affiliation),
  }
}

async function saveVisibility() {
  visibilitySaving.value = true
  visibilityError.value = ''
  visibilityNote.value = ''
  try {
    const data = await memoryApi.updateProfileVisibility(visibility.value)
    visibility.value = { ...data }
    visibilityNote.value = '资料可见性已更新'
  } catch (e) {
    visibilityError.value = extractErrorMessage(e, '保存可见性失败')
  } finally {
    visibilitySaving.value = false
  }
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
      : '该账号暂无借阅记录，暂无可派生的偏好标签'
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
    actionNote.value = '长期记忆已全部清空，之后会重新开始积累。'
    await load()
  } catch (e) {
    actionError.value = extractErrorMessage(e, '清空失败')
  } finally {
    busy.value = false
  }
}

// 另一标签页换号后 auth store 会同步；旧账号的画像与推荐不能继续留在屏幕上。
watch(
  () => auth.user?.id || auth.user?.username || '',
  () => {
    profile.value = null
    actionError.value = ''
    actionNote.value = ''
    busy.value = false
    showResetConfirm.value = false
    showClearRecommendationsConfirm.value = false
    if (auth.isAuthenticated) load()
  },
)

onMounted(() => {
  if (auth.isAuthenticated) load()
})
</script>

<template>
  <div class="memory-page">
    <header class="memory-head">
      <div class="head-copy">
        <p class="eyebrow">个人数据</p>
        <h1>长期记忆</h1>
        <p class="page-subtitle">汇集偏好标签、阅读特征与推荐反馈</p>
      </div>
      <button
        class="btn rebuild-btn"
        type="button"
        :disabled="busy || !canRebuild"
        :title="canRebuild ? '' : '暂无借阅记录可派生偏好标签'"
        @click="rebuild"
      >
        <AppIcon name="refresh-cw" :size="15" />
        按借阅记录重新生成
      </button>
    </header>

    <p v-if="profile && !canRebuild" class="rebuild-hint">暂无借阅记录无法重新生成画像</p>

    <div v-if="actionNote" class="banner note" role="status">
      <AppIcon name="check-circle" :size="15" />
      <span>{{ actionNote }}</span>
    </div>
    <div v-if="actionError" class="banner error" role="alert">
      <AppIcon name="info" :size="15" />
      <span>{{ actionError }}</span>
    </div>
    <div v-if="error" class="banner error" role="alert">
      <AppIcon name="info" :size="15" />
      <span>{{ error }}</span>
      <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
    </div>

    <div v-if="loading" class="loading-state" role="status">
      <AppIcon name="loader" :size="18" />
      <span>加载中…</span>
    </div>

    <template v-else-if="profile">
      <section class="stats" aria-label="记忆概览">
        <div class="stat">
          <span class="stat-value">{{ tags.length }}</span>
          <span class="stat-label">偏好标签</span>
        </div>
        <div class="stat">
          <span class="stat-value">{{ borrowingCategories.length }}</span>
          <span class="stat-label">借阅分类</span>
        </div>
        <div class="stat">
          <span class="stat-value">{{ recommendations.length }}</span>
          <span class="stat-label">推荐书目</span>
        </div>
      </section>

      <div class="memory-grid">
        <section class="card tags-card">
          <header class="card-head">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="target" :size="16" />
              </span>
              <h2>偏好标签</h2>
              <span v-if="tags.length" class="count">{{ tags.length }}</span>
            </div>
          </header>

          <div v-if="!tags.length" class="empty">
            <span class="empty-icon">
              <AppIcon name="target" :size="18" />
            </span>
            <p class="empty-title">暂无偏好标签</p>
          </div>
          <div v-else class="tag-grid">
            <div v-for="t in tags" :key="t.tag" class="tag-item">
              <div class="tag-line">
                <span class="tag-name" :title="t.tag">{{ t.tag }}</span>
                <span class="tag-weight" title="权重">{{ t.weight }}</span>
              </div>
              <span class="tag-bar" aria-hidden="true">
                <span class="tag-bar-fill" :style="{ width: barPercent(t.weight, maxWeight) }"></span>
              </span>
              <span class="tag-source" :data-source="t.source">
                {{ sourceLabel(t.source) }}
              </span>
            </div>
          </div>
        </section>

        <section class="card rec-card">
          <header class="card-head row">
            <div class="card-title">
              <span class="card-icon">
                <AppIcon name="clock" :size="16" />
              </span>
              <h2>最近推荐</h2>
              <span v-if="recommendations.length" class="count">{{ recommendations.length }}</span>
            </div>
            <button
              v-if="recommendations.length"
              type="button"
              class="ghost-action danger"
              :disabled="busy"
              @click="showClearRecommendationsConfirm = true"
            >
              <AppIcon name="trash2" :size="13" />
              清除记录
            </button>
          </header>

          <div v-if="!recommendations.length" class="empty">
            <span class="empty-icon">
              <AppIcon name="book-open" :size="18" />
            </span>
            <p class="empty-title">暂无推荐记录</p>
          </div>
          <ul v-else class="rec-list">
            <li v-for="(r, i) in recommendations" :key="r.id || i">
              <span class="rec-icon">
                <AppIcon name="book-open" :size="14" />
              </span>
              <span class="rec-title" :title="r.title">{{ r.title }}</span>
              <span v-if="r.created_at" class="rec-date">{{ formatDate(r.created_at) }}</span>
            </li>
          </ul>
        </section>

        <aside class="memory-side">
          <section class="card profile-card">
            <header class="card-head">
              <div class="card-title">
                <span class="card-icon">
                  <AppIcon name="user" :size="16" />
                </span>
                <h2>阅读画像</h2>
              </div>
            </header>

            <div class="identity">
              <span class="identity-avatar" aria-hidden="true">{{ initial }}</span>
              <div class="identity-copy">
                <strong>{{ profile.full_name || profile.username }}</strong>
                <span v-if="profile.full_name">@{{ profile.username }}</span>
              </div>
            </div>

            <dl v-if="identity.length" class="facts">
              <div v-for="[label, value] in identity" :key="label">
                <dt>{{ label }}</dt>
                <dd>{{ value }}</dd>
              </div>
            </dl>

            <div class="visibility-block">
              <label class="visibility-label" for="profile-visibility">资料可见性</label>
              <select
                id="profile-visibility"
                v-model="visibility.profile_visibility"
                class="form-select"
                :disabled="visibilitySaving"
              >
                <option value="public">公开：登录读者可见</option>
                <option value="peers">仅撮合：只出现在学习伙伴结果</option>
                <option value="private">私密：仅自己与管理员可见</option>
              </select>
              <label class="visibility-check">
                <input v-model="visibility.show_affiliation" type="checkbox" :disabled="visibilitySaving" />
                <span>在撮合结果中显示院系与专业</span>
              </label>
              <p class="muted small">公开会进入读者列表；仅撮合不会进入列表；院系与专业默认隐藏</p>
              <p v-if="visibilityError" class="visibility-error" role="alert">
                {{ visibilityError }}
              </p>
              <p v-if="visibilityNote" class="visibility-note" role="status">{{ visibilityNote }}</p>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                :disabled="visibilitySaving"
                @click="saveVisibility"
              >
                {{ visibilitySaving ? '保存中…' : '保存可见性' }}
              </button>
            </div>
          </section>

          <section class="card">
            <header class="card-head">
              <div class="card-title">
                <span class="card-icon">
                  <AppIcon name="book-open" :size="16" />
                </span>
                <h2>借阅分类</h2>
              </div>
            </header>
            <p v-if="!borrowingCategories.length" class="muted small">暂无可派生的分类偏好</p>
            <div v-else class="chips">
              <span v-for="c in borrowingCategories" :key="c" class="category-chip">
                {{ categoryLabel(c) }}
              </span>
            </div>
          </section>

          <section v-if="hasMemory" class="card danger-card">
            <header class="card-head">
              <div class="card-title">
                <span class="card-icon danger">
                  <AppIcon name="trash2" :size="16" />
                </span>
                <h2>清空全部记忆</h2>
              </div>
            </header>
            <p class="danger-text">删除全部偏好标签与记忆条目，不可撤销</p>
            <button
              class="btn btn-danger btn-sm"
              type="button"
              :disabled="busy"
              @click="showResetConfirm = true"
            >
              清空全部记忆
            </button>
          </section>
        </aside>
      </div>
    </template>

    <ConfirmDialog
      :show="showClearRecommendationsConfirm"
      title="清除推荐记录"
      message="删除全部推荐与推荐反馈记录，偏好标签、对话历史和借阅记录不受影响"
      @confirm="confirmClearRecommendations"
      @cancel="showClearRecommendationsConfirm = false"
    />

    <ConfirmDialog
      :show="showResetConfirm"
      title="清空全部记忆"
      message="删除全部偏好标签与记忆条目，不可撤销，对话历史不受影响"
      @confirm="confirmReset"
      @cancel="showResetConfirm = false"
    />
  </div>
</template>

<style scoped>
.memory-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  padding-bottom: var(--space-12);
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}

/* 页头 */
.memory-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-copy {
  min-width: 0;
}

.memory-head h1 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-display-md);
  font-weight: var(--weight-regular);
  line-height: var(--leading-tight);
}

.rebuild-btn {
  flex-shrink: 0;
  white-space: nowrap;
}

.rebuild-hint {
  margin: calc(var(--space-3) * -1) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

/* 状态条 */
.banner {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.banner svg {
  flex-shrink: 0;
  margin-top: 1px;
}

.note {
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
}

.error {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.loading-state {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-8) 0;
  justify-content: center;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

/* 概览 */
.stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: var(--space-3) 0;
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  min-width: 0;
}

.stat + .stat {
  border-left: 1px solid var(--color-border-light);
}

.stat-value {
  font-size: var(--text-xl);
  font-weight: var(--weight-semibold);
  font-variant-numeric: tabular-nums;
}

.stat-label {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

/* 布局 */
.memory-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(280px, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.tags-card {
  grid-column: 1;
  grid-row: 1;
}

.rec-card {
  grid-column: 1;
  grid-row: 2;
}

.memory-side {
  grid-column: 2;
  grid-row: 1 / span 2;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

/* 卡片 */
.card {
  min-width: 0;
  padding: var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.card-head {
  margin-bottom: var(--space-4);
}

.card-head.row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.card-title h2 {
  margin: 0;
  font-size: var(--text-base);
}

.card-icon {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-primary-text);
}

.card-icon.danger {
  color: var(--color-error);
}

.count {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
}

/* 偏好标签 */
.tag-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: var(--space-2);
}

.tag-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.tag-line {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  min-width: 0;
}

.tag-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.tag-weight {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}

.tag-bar {
  display: block;
  height: 4px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  overflow: hidden;
}

.tag-bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--color-primary-strong);
}

.tag-source {
  align-self: flex-start;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

/* 借阅派生用主色标出：它是「重新生成」会替换的那一类 */
.tag-source[data-source='borrowing'] {
  background: var(--color-primary-light);
  color: var(--color-primary-text);
}

/* 空状态 */
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: var(--space-8) var(--space-3);
  text-align: center;
}

.empty-icon {
  display: inline-grid;
  place-items: center;
  width: 36px;
  height: 36px;
  margin-bottom: 2px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
}

.empty-title {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}

/* 最近推荐 */
.ghost-action {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.ghost-action.danger:hover:not(:disabled) {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.ghost-action:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.rec-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.rec-list li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 8px 0;
  border-top: 1px solid var(--color-border-light);
  font-size: var(--text-sm);
}

.rec-list li:first-child {
  padding-top: 0;
  border-top: 0;
}

.rec-icon {
  display: inline-flex;
  flex-shrink: 0;
  color: var(--color-text-muted);
}

.rec-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rec-date {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

/* 读者画像 */
.identity {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.identity-avatar {
  display: inline-grid;
  place-items: center;
  width: 42px;
  height: 42px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-primary-text);
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
}

.identity-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.identity-copy strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--text-base);
}

.identity-copy span {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
  gap: var(--space-3);
  margin: 0;
}

.facts dt {
  margin-bottom: 2px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.facts dd {
  margin: 0;
  font-size: var(--text-sm);
  overflow-wrap: anywhere;
}

.visibility-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border-light);
}

.visibility-label {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.visibility-check {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.visibility-check input {
  accent-color: var(--color-primary);
}

.visibility-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

.visibility-note {
  margin: 0;
  color: var(--color-success-text);
  font-size: var(--text-xs);
}

/* 借阅分类 */
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.category-chip {
  padding: 4px 11px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

/* 危险操作 */
.danger-card {
  background: var(--color-error-bg);
}

.danger-text {
  margin: 0 0 var(--space-4);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  line-height: var(--leading-body);
}

/* 窄屏 */
@media (max-width: 900px) {
  .memory-grid {
    grid-template-columns: 1fr;
  }

  .tags-card,
  .rec-card,
  .memory-side {
    grid-column: 1;
    grid-row: auto;
  }
}

@media (max-width: 767px) {
  .memory-page {
    padding-bottom: var(--space-8);
  }

  .rebuild-btn {
    width: 100%;
  }

  .tag-grid {
    grid-template-columns: 1fr;
  }
}
</style>
