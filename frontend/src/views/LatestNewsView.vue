<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import * as newsApi from '../api/latestNews'
import { extractErrorMessage } from '../api/client'
import { useAuthStore } from '../stores/auth'
import AppIcon from '../components/common/AppIcon.vue'
import BaseModal from '../components/common/BaseModal.vue'
import PagerBar from '../components/common/PagerBar.vue'
import TaskStatus from '../components/common/TaskStatus.vue'
import { notify } from '../composables/useNotice'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { useBackgroundTask } from '../composables/useBackgroundTask'
import { NEWS_STATUS, categoryLabel } from '../utils/displayLabels'
import { formatDate, formatDateTime } from '../utils/format'
import { scrollBehavior } from '../utils/motion'
import { safeExternalUrl } from '../utils/url'

const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)
const tabs = [
  { key: '', label: '全部消息' },
  { key: 'latest', label: '最新资讯' },
  { key: 'notice', label: '通知公告' },
  { key: 'lecture', label: '讲座信息' },
]
// 状态文案的映射本体在 `utils/displayLabels.js`：同一状态在列表徽章、
// 筛选下拉与详情里必须同一副面孔。
const statusLabels = NEWS_STATUS
const statusFilters = ['published', 'pending', 'withdrawn', 'rejected'].map((key) => ({
  key,
  label: NEWS_STATUS[key],
}))
const activeCategory = ref('')
const activeStatus = ref('')
const query = ref('')
const items = ref([])
const total = ref(0)
const status = ref(null)
const syncing = ref(false)
const editingId = ref(null)
const saving = ref(false)
const statusSavingIds = ref([])
const viewing = ref(null)
const page = ref(1)
const pageSize = 20
const editForm = ref({})
const errorAction = ref(null)

// 列表与同步状态是两个数据集、两条防过期线（原实现共享一个 loadSeq）。
// 状态请求用独立 guard 实例：它由列表收口后追加发出，旧实现里它不碰
// loading 也不进错误横幅 —— 共用主 guard 会让 loading 在状态请求期间重新点亮。
const { loading, error, run: runList } = useAsyncGuard('消息加载失败，请稍后重试。')
const { run: runStatus } = useAsyncGuard()

async function load() {
  errorAction.value = null
  const result = await runList(
    () =>
      newsApi.listLatestNews({
        category: activeCategory.value,
        q: query.value.trim(),
        status: activeStatus.value,
        includeUnpublished: isAdmin.value,
        page: page.value,
        size: pageSize,
      }),
    { latest: true, latestKey: 'latest-news-list' },
  )
  // undefined = 过期丢弃或失败（失败文案已进 guard 的 error ref）
  if (!result) return
  items.value = result.items
  total.value = result.total
  // 同步状态是附加信息，不能阻塞列表收口；慢请求会让整页停在「正在加载」。
  if (isAdmin.value) loadStatus()
  else status.value = null
}

async function loadStatus() {
  // 状态拉取失败按「无状态」处理（返回 null），不进错误横幅；undefined 只剩
  // 「过期丢弃」一种含义，不能覆盖新请求已写入的状态。
  const nextStatus = await runStatus(
    async () => {
      try {
        return await newsApi.getLatestNewsStatus()
      } catch {
        return null
      }
    },
    { latest: true, latestKey: 'latest-news-status' },
  )
  if (nextStatus === undefined) return
  status.value = nextStatus
}

/** 撤下 / 改状态后当前页可能已经空了，回退一页再取。 */
async function reloadKeepingPage() {
  await load()
  if (!items.value.length && page.value > 1) {
    page.value -= 1
    await load()
  }
}

let searchTimer
watch([activeCategory, activeStatus, query], () => {
  page.value = 1
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, query.value ? 250 : 0)
})
watch(isAdmin, (admin) => {
  // 角色被撤下时，上一身份打开的待审核详情/编辑表单不能继续留在屏幕上。
  if (!admin) {
    viewing.value = null
    editingId.value = null
  }
  load()
})
onMounted(load)
// 卸载要清掉待触发的防抖：否则离开本页后它照样会发一次列表请求
onUnmounted(() => clearTimeout(searchTimer))

// 手动同步是后台任务：提交立即返回 202，整轮抓取 + AI 审核按 task_id 轮询。
// start() 到终态才 resolve，`syncing` 因此覆盖整个后台执行期，按钮不会提前恢复。
const syncTask = useBackgroundTask()
const { elapsed: syncTaskElapsed, statusLabel: syncTaskStatusLabel } = syncTask

async function sync() {
  if (syncing.value) return
  syncing.value = true
  error.value = ''
  try {
    await syncTask.start(() => newsApi.syncLatestNews(), {
      onDone: async (res) => {
        notify(
          `${res?.status === 'partial' ? '部分同步完成' : '同步完成'}：检查 ${res?.fetched ?? 0} 条，新增 ${res?.added ?? 0} 条，审核通过 ${res?.published ?? 0} 条，待审核 ${res?.pending ?? 0} 条。${res?.error || ''}`,
        )
        await load()
      },
      onError: (err) => {
        if (err?.response?.status === 409) {
          // 同步面板 / 定时任务正在跑（detail 无 task_id）：瞬时冲突，轻提示即可。
          // 同 key 任务在跑的 409 带 task_id，useBackgroundTask 已转投轮询，不会到这里。
          notify(extractErrorMessage(err, '同步失败，请检查网络或服务日志。'), 'error')
        } else {
          error.value = extractErrorMessage(err, '同步失败，请检查网络或服务日志。')
          errorAction.value = sync
        }
      },
    })
  } finally {
    syncing.value = false
  }
}

async function openDetail(item) {
  try {
    viewing.value = await newsApi.getLatestNews(item.id)
  } catch (e) {
    error.value = extractErrorMessage(e, '消息详情加载失败，请重试。')
    errorAction.value = () => openDetail(item)
  }
}

async function startEdit(item) {
  try {
    const fullItem = await newsApi.getLatestNews(item.id)
    editingId.value = item.id
    editForm.value = {
      title: fullItem.title,
      category: fullItem.category,
      summary: fullItem.summary || '',
      content: fullItem.content || '',
      source_url: fullItem.source_url,
      published_at: fullItem.published_at ? fullItem.published_at.slice(0, 10) : '',
    }
  } catch (e) {
    error.value = extractErrorMessage(e, '消息详情加载失败，请重试。')
    errorAction.value = () => startEdit(item)
  }
}

async function saveEdit(item, statusValue) {
  saving.value = true
  try {
    const payload = {
      ...editForm.value,
      published_at: editForm.value.published_at ? `${editForm.value.published_at}T00:00:00` : null,
    }
    if (statusValue) payload.status = statusValue
    await newsApi.updateLatestNews(item.id, payload)
    editingId.value = null
    errorAction.value = null
    notify(statusValue === 'published' ? '消息已发布' : '消息已保存。')
    await reloadKeepingPage()
  } catch (e) {
    error.value = extractErrorMessage(e, '保存失败，请重试。')
    errorAction.value = () => saveEdit(item, statusValue)
  } finally {
    saving.value = false
  }
}

async function setStatus(item, nextStatus) {
  if (statusSavingIds.value.includes(item.id)) return
  statusSavingIds.value = [...statusSavingIds.value, item.id]
  error.value = ''
  try {
    await newsApi.updateLatestNews(item.id, { status: nextStatus })
    errorAction.value = null
    notify(nextStatus === 'published' ? '消息已发布' : '消息已撤下')
    await reloadKeepingPage()
  } catch (e) {
    error.value = extractErrorMessage(e, '状态更新失败')
    errorAction.value = () => setStatus(item, nextStatus)
  } finally {
    statusSavingIds.value = statusSavingIds.value.filter((id) => id !== item.id)
  }
}

async function retryError() {
  const action = errorAction.value
  error.value = ''
  errorAction.value = null
  if (action) await action()
  else await load()
}

function pageChange(next) {
  page.value = next
  load()
  window.scrollTo({ top: 0, behavior: scrollBehavior() })
}
</script>

<template>
  <div class="news-page">
    <header class="news-heading">
      <div class="head-copy">
        <p class="eyebrow">嘉庚学院图书馆 · 官方资讯</p>
        <h1>最新消息</h1>
        <p class="page-subtitle">汇集图书馆最新资讯、通知公告与讲座信息</p>
      </div>
      <button v-if="isAdmin" class="btn btn-secondary" type="button" :disabled="syncing" @click="sync">
        <AppIcon name="refresh-cw" :size="15" />
        {{ syncing ? '正在同步…' : '立即同步' }}
      </button>
    </header>

    <TaskStatus
      :running="syncTask.running.value"
      :status-label="syncTaskStatusLabel"
      :elapsed="syncTaskElapsed"
    />

    <section v-if="isAdmin && status" class="stat-strip" aria-label="同步与审核状态">
      <div class="item">
        <span class="value">{{ status.published }}</span>
        <span class="label">已发布</span>
      </div>
      <div class="item">
        <span class="value">{{ status.pending }}</span>
        <span class="label">待审核</span>
      </div>
      <div class="item">
        <span class="value">{{ status.withdrawn }}</span>
        <span class="label">已撤下</span>
      </div>
      <div class="item">
        <span
          class="value"
          :title="status.last_sync?.finished_at ? formatDateTime(status.last_sync.finished_at) : '尚未同步'"
        >
          {{ status.last_sync?.finished_at ? formatDate(status.last_sync.finished_at) : '尚未同步' }}
        </span>
        <span class="label">最近同步</span>
      </div>
    </section>

    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
      <span class="banner-actions">
        <button class="btn btn-secondary btn-sm" type="button" @click="retryError">重试</button>
        <button class="btn btn-ghost btn-sm" type="button" @click="error = ''">关闭</button>
      </span>
    </div>

    <section class="list-toolbar">
      <div class="segmented" role="group" aria-label="消息栏目">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          :class="{ active: activeCategory === tab.key }"
          :aria-pressed="activeCategory === tab.key"
          @click="activeCategory = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>
      <select v-if="isAdmin" v-model="activeStatus" class="toolbar-select" aria-label="消息状态">
        <option value="">全部状态</option>
        <option v-for="s in statusFilters" :key="s.key" :value="s.key">{{ s.label }}</option>
      </select>
      <label class="search-field">
        <AppIcon name="search" :size="15" />
        <input v-model="query" type="search" placeholder="搜索标题或内容" aria-label="搜索消息" />
      </label>
    </section>

    <div v-if="loading" class="state-card" role="status">
      <AppIcon name="loader" :size="18" />
      <span>正在加载最新消息…</span>
    </div>
    <div v-else-if="!items.length" class="empty-state">
      <AppIcon name="newspaper" :size="36" />
      <p>{{ isAdmin ? '当前没有匹配的消息' : '暂时没有已发布的消息' }}</p>
      <span class="muted small">{{ isAdmin ? '可尝试更换栏目或关键词' : '新消息发布后会显示在这里' }}</span>
    </div>

    <!-- 列表容器不加 aria-live：切换栏目/翻页会整列重渲染，读屏会把所有卡片正文念一遍。
         只播报结果条数，作为筛选与翻页的唯一读屏反馈。 -->
    <section v-else class="news-list">
      <p class="sr-only" role="status" aria-live="polite">共 {{ total }} 条消息</p>
      <article v-for="item in items" :key="item.id" class="news-card">
        <div class="card-topline">
          <span class="category-badge" :class="`category-${item.category}`">{{
            categoryLabel(item.category)
          }}</span>
          <span v-if="isAdmin" class="status-badge" :class="`status-${item.status}`">{{
            statusLabels[item.status]
          }}</span>
          <time :datetime="item.published_at || undefined">{{
            formatDate(item.published_at, { empty: '日期未注明', style: 'long' })
          }}</time>
        </div>
        <template v-if="editingId !== item.id">
          <h2>
            <button type="button" class="news-title-button" @click="openDetail(item)">
              {{ item.title }}
            </button>
          </h2>
          <p v-if="item.summary" class="news-summary">{{ item.summary }}</p>
          <p v-if="isAdmin && item.review_reason" class="review-note">审核说明：{{ item.review_reason }}</p>
          <footer class="card-footer">
            <div class="footer-links">
              <button type="button" class="read-more" @click="openDetail(item)">
                查看全文
                <AppIcon name="file-text" :size="14" />
              </button>
              <a
                class="original-link"
                :href="safeExternalUrl(item.source_url)"
                target="_blank"
                rel="noopener noreferrer"
              >
                阅读官网原文
                <AppIcon name="external-link" :size="14" />
              </a>
            </div>
            <div v-if="isAdmin" class="admin-actions">
              <button type="button" class="btn btn-secondary btn-sm" @click="startEdit(item)">编辑</button>
              <button
                v-if="item.status !== 'published'"
                type="button"
                class="btn btn-sm"
                :disabled="statusSavingIds.includes(item.id)"
                @click="setStatus(item, 'published')"
              >
                {{ statusSavingIds.includes(item.id) ? '处理中…' : '发布' }}
              </button>
              <button
                v-else
                type="button"
                class="btn btn-ghost-danger btn-sm"
                :disabled="statusSavingIds.includes(item.id)"
                @click="setStatus(item, 'withdrawn')"
              >
                {{ statusSavingIds.includes(item.id) ? '处理中…' : '撤下' }}
              </button>
            </div>
          </footer>
        </template>
        <form v-else class="edit-form" @submit.prevent="saveEdit(item)">
          <label>标题<input v-model="editForm.title" required maxlength="500" /></label>
          <div class="edit-grid">
            <label
              >栏目<select v-model="editForm.category">
                <option value="latest">最新资讯</option>
                <option value="notice">通知公告</option>
                <option value="lecture">讲座信息</option>
              </select></label
            >
            <label>发布日期<input v-model="editForm.published_at" type="date" /></label>
          </div>
          <label>摘要<textarea v-model="editForm.summary" rows="3" maxlength="2000" /></label>
          <label>正文<textarea v-model="editForm.content" rows="7" maxlength="30000" /></label>
          <label>官网链接<input v-model="editForm.source_url" type="url" required /></label>
          <div class="edit-actions">
            <button type="button" class="btn btn-secondary btn-sm" @click="editingId = null">取消</button>
            <button type="submit" class="btn btn-sm" :disabled="saving">
              {{ saving ? '保存中…' : '保存修改' }}
            </button>
            <button
              v-if="item.status !== 'published'"
              type="button"
              class="btn btn-sm"
              :disabled="saving"
              @click="saveEdit(item, 'published')"
            >
              保存并发布
            </button>
          </div>
        </form>
      </article>
    </section>

    <BaseModal v-if="viewing" :title="viewing.title" max-width="920px" @close="viewing = null">
      <div class="article-view">
        <p class="article-meta">
          <span class="category-badge" :class="`category-${viewing.category}`">{{
            categoryLabel(viewing.category)
          }}</span>
          <time :datetime="viewing.published_at || undefined">{{
            formatDate(viewing.published_at, { empty: '日期未注明', style: 'long' })
          }}</time>
        </p>
        <div v-if="viewing.content_html" class="article-html" v-html="viewing.content_html"></div>
        <p v-else-if="viewing.content" class="article-plain">{{ viewing.content }}</p>
        <p v-else class="article-empty">这篇消息暂时没有可显示的正文，请阅读官网原文</p>
        <footer class="article-footer">
          <a
            class="original-link"
            :href="safeExternalUrl(viewing.source_url)"
            target="_blank"
            rel="noopener noreferrer"
          >
            阅读官网原文
            <AppIcon name="external-link" :size="14" />
          </a>
        </footer>
      </div>
    </BaseModal>

    <PagerBar :page="page" :page-size="pageSize" :total="total" @change="pageChange" />
  </div>
</template>

<style scoped>
.news-page {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  color: var(--color-text);
}

.news-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-copy {
  min-width: 0;
}

.news-heading h1 {
  margin: 0 0 var(--space-2);
  font-size: var(--text-display-md);
  font-weight: var(--weight-regular);
  line-height: var(--leading-tight);
}

.news-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.news-card {
  padding: var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-bg-subtle);
}

.news-card h2 {
  margin: var(--space-3) 0 var(--space-2);
  font-size: var(--text-lg);
  line-height: 1.45;
}

.news-card h2 a,
.news-title-button {
  color: inherit;
  text-decoration: none;
}

.news-title-button {
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.news-card h2 a:hover,
.news-title-button:hover {
  color: var(--color-primary-text);
}

.card-topline {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.card-topline time {
  margin-left: auto;
  white-space: nowrap;
}

.category-badge,
.status-badge {
  padding: 3px 9px;
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.banner-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

.category-notice {
  color: var(--color-warning-text);
  background: var(--color-warning-bg);
}

/* 讲座徽章用共享的紫色强调令牌：暗色主题有对应一组值，不需要本页再各写一份。 */
.category-lecture {
  color: var(--color-accent);
  background: var(--color-accent-bg);
}

.status-badge {
  color: var(--color-text-muted);
}

.status-published {
  color: var(--color-success-text);
  background: var(--color-success-bg);
}

.status-pending {
  color: var(--color-warning-text);
  background: var(--color-warning-bg);
}

.status-rejected {
  color: var(--color-error-text);
  background: var(--color-error-bg);
}

.news-summary {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--color-text-muted);
  line-height: var(--leading-loose);
  white-space: pre-line;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.review-note {
  margin: var(--space-2) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
}

.footer-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
}

.read-more {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  cursor: pointer;
}

.read-more:hover {
  text-decoration: underline;
}

.original-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  text-decoration: none;
}

/* 外链悬停：与本页 .read-more 同款下划线。全局 a:hover 已统一用文字色，
   链接本身没有下划线时必须自己给出可点反馈。 */
.original-link:hover {
  text-decoration: underline;
}

.article-view {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.article-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.article-html {
  overflow-x: auto;
  font-size: var(--text-sm);
  line-height: 1.85;
  overflow-wrap: anywhere;
}

.article-html :deep(p) {
  margin: 0 0 12px;
}

.article-html :deep(h1),
.article-html :deep(h2),
.article-html :deep(h3),
.article-html :deep(h4),
.article-html :deep(h5),
.article-html :deep(h6) {
  margin: 18px 0 10px;
  font-size: var(--text-lg);
  line-height: 1.4;
}

.article-html :deep(ul),
.article-html :deep(ol) {
  margin: 0 0 12px;
  padding-left: 22px;
}

.article-html :deep(li) {
  margin-bottom: 5px;
}

.article-html :deep(img) {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 14px auto;
  border-radius: var(--radius-sm);
}

.article-html :deep(table) {
  width: 100%;
  margin: 14px 0;
  border-collapse: collapse;
  font-size: var(--text-sm);
}

.article-html :deep(th),
.article-html :deep(td) {
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  text-align: left;
  vertical-align: top;
}

.article-html :deep(th) {
  background: var(--color-bg-subtle);
  font-weight: var(--weight-semibold);
}

.article-html :deep(a) {
  color: var(--color-primary-text);
  text-decoration: underline;
  overflow-wrap: anywhere;
}

.article-html :deep(blockquote) {
  margin: 14px 0;
  padding: 8px 14px;
  border-left: 3px solid var(--color-primary);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
}

.article-html :deep(pre) {
  padding: 10px;
  overflow-x: auto;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-sm);
}

.article-plain {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.8;
}

.article-empty {
  margin: 0;
  color: var(--color-text-muted);
}

.article-footer {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
  border-top: 1px solid var(--color-border);
}

.admin-actions,
.edit-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.edit-form {
  display: grid;
  gap: 13px;
  margin-top: 15px;
}

.edit-form label {
  display: grid;
  gap: 6px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.edit-form input,
.edit-form textarea,
.edit-form select {
  width: 100%;
  min-height: 40px;
  padding: 9px 11px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  font: inherit;
}

.edit-form textarea {
  resize: vertical;
}

.edit-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.edit-actions {
  justify-content: flex-end;
  margin-top: var(--space-1);
}

/* 加载占位块：竖排（图标在上、文案在下）。外壳属性见 style.css 的 .state-card。 */
.state-card {
  display: grid;
  place-items: center;
  gap: var(--space-2);
  min-height: 210px;
}

@media (max-width: 640px) {
  .news-heading {
    align-items: flex-start;
    flex-direction: column;
    gap: var(--space-3);
  }

  .news-heading > .btn {
    width: 100%;
  }

  .list-toolbar > .segmented {
    flex: 1 1 100%;
  }

  .list-toolbar > .segmented button {
    flex: 1;
  }

  .news-card {
    padding: var(--space-4);
  }

  .card-topline {
    flex-wrap: wrap;
  }

  .card-topline time {
    width: 100%;
    margin: 2px 0 0;
  }

  .card-footer {
    align-items: flex-start;
    flex-direction: column;
  }

  .edit-grid {
    grid-template-columns: 1fr;
  }
}
</style>
