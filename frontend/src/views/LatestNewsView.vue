<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import * as newsApi from '../api/latestNews'
import { extractErrorMessage } from '../api/client'
import { useAuthStore } from '../stores/auth'
import AppIcon from '../components/common/AppIcon.vue'
import BaseModal from '../components/common/BaseModal.vue'
import { categoryLabel } from '../utils/displayLabels'
import { formatDate, formatDateTime } from '../utils/format'

const auth = useAuthStore()
const isAdmin = computed(() => auth.isAdmin)
const tabs = [
  { key: '', label: '全部消息' },
  { key: 'latest', label: '最新资讯' },
  { key: 'notice', label: '通知公告' },
  { key: 'lecture', label: '讲座信息' },
]
const statusLabels = { published: '已发布', pending: '待审核', withdrawn: '已撤下', rejected: '未通过' }
const activeCategory = ref('')
const query = ref('')
const items = ref([])
const total = ref(0)
const status = ref(null)
const loading = ref(false)
const syncing = ref(false)
const error = ref('')
const notice = ref('')
const editingId = ref(null)
const saving = ref(false)
const viewing = ref(null)
const page = ref(1)
const pageSize = 20
const editForm = ref({})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await newsApi.listLatestNews({
      category: activeCategory.value,
      q: query.value.trim(),
      includeUnpublished: isAdmin.value,
      page: page.value,
      size: pageSize,
    })
    items.value = result.items
    total.value = result.total
    if (isAdmin.value) status.value = await newsApi.getLatestNewsStatus()
  } catch (e) {
    error.value = extractErrorMessage(e, '消息加载失败，请稍后重试。')
  } finally {
    loading.value = false
  }
}

let searchTimer
watch([activeCategory, query], () => {
  page.value = 1
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, query.value ? 250 : 0)
})
watch(isAdmin, load)
onMounted(load)
// 卸载要清掉待触发的防抖：否则离开本页后它照样会发一次列表请求
onUnmounted(() => clearTimeout(searchTimer))

async function sync() {
  syncing.value = true
  notice.value = ''
  error.value = ''
  try {
    const run = await newsApi.syncLatestNews()
    notice.value = `${run.status === 'partial' ? '部分同步完成' : '同步完成'}：检查 ${run.fetched} 条，新增 ${run.added} 条，AI 审核发布 ${run.published} 条，待审核 ${run.pending} 条。${run.error || ''}`
    await load()
  } catch (e) {
    error.value = extractErrorMessage(e, '同步失败，请检查网络或服务日志。')
  } finally {
    syncing.value = false
  }
}

async function openDetail(item) {
  try {
    viewing.value = await newsApi.getLatestNews(item.id)
  } catch (e) {
    error.value = extractErrorMessage(e, '消息详情加载失败，请重试。')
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
    notice.value = statusValue === 'published' ? '消息已发布。' : '消息已保存。'
    await load()
  } catch (e) {
    error.value = extractErrorMessage(e, '保存失败，请重试。')
  } finally {
    saving.value = false
  }
}

async function setStatus(item, nextStatus) {
  try {
    await newsApi.updateLatestNews(item.id, { status: nextStatus })
    notice.value = nextStatus === 'published' ? '消息已发布。' : '消息已撤下。'
    await load()
  } catch (e) {
    error.value = extractErrorMessage(e, '状态更新失败。')
  }
}

function pageChange(next) {
  page.value = next
  load()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}
</script>

<template>
  <main class="news-page">
    <header class="news-heading">
      <div>
        <p class="eyebrow">嘉庚学院图书馆 · 官方资讯</p>
        <h1>最新消息</h1>
        <p class="heading-copy">汇集图书馆最新资讯、通知公告与讲座信息，内容直达官网原文。</p>
      </div>
      <button v-if="isAdmin" class="sync-button" type="button" :disabled="syncing" @click="sync">
        <AppIcon name="refresh-cw" :size="16" />
        {{ syncing ? '正在同步…' : '立即同步' }}
      </button>
    </header>

    <section v-if="isAdmin && status" class="admin-status" aria-label="同步与审核状态">
      <div>
        <strong>{{ status.published }}</strong
        ><span>已发布</span>
      </div>
      <div>
        <strong>{{ status.pending }}</strong
        ><span>待审核</span>
      </div>
      <div>
        <strong>{{ status.withdrawn }}</strong
        ><span>已撤下</span>
      </div>
      <div class="sync-meta">
        <span>最近同步</span>
        <strong>{{
          status.last_sync?.finished_at ? formatDateTime(status.last_sync.finished_at) : '尚未同步'
        }}</strong>
      </div>
    </section>

    <p v-if="notice" class="notice-message" role="status">{{ notice }}</p>
    <p v-if="error" class="error-message" role="alert">{{ error }}</p>

    <section class="news-toolbar">
      <div class="category-tabs" role="tablist" aria-label="消息栏目">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          :class="{ active: activeCategory === tab.key }"
          role="tab"
          :aria-selected="activeCategory === tab.key"
          @click="activeCategory = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>
      <label class="search-box">
        <AppIcon name="search" :size="17" />
        <input v-model="query" type="search" placeholder="搜索标题或内容" aria-label="搜索消息" />
      </label>
    </section>

    <div v-if="loading" class="state-card">正在加载最新消息…</div>
    <div v-else-if="!items.length" class="state-card empty-state">
      <span class="empty-icon"><AppIcon name="calendar" :size="24" /></span>
      <strong>{{ isAdmin ? '当前没有匹配的消息' : '暂时没有已发布的消息' }}</strong>
      <span>{{ isAdmin ? '可尝试更换栏目或关键词。' : '新消息发布后会显示在这里。' }}</span>
    </div>

    <section v-else class="news-list" aria-live="polite">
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
            <a :href="item.source_url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a>
          </h2>
          <p v-if="item.summary" class="news-summary">{{ item.summary }}</p>
          <p v-if="isAdmin && item.review_reason" class="review-note">审核说明：{{ item.review_reason }}</p>
          <footer class="card-footer">
            <div class="footer-links">
              <button type="button" class="read-more" @click="openDetail(item)">
                查看全文 <AppIcon name="file-text" :size="14" />
              </button>
              <a class="original-link" :href="item.source_url" target="_blank" rel="noopener noreferrer">
                阅读官网原文 <AppIcon name="upload-cloud" :size="14" />
              </a>
            </div>
            <div v-if="isAdmin" class="admin-actions">
              <button type="button" @click="startEdit(item)">编辑</button>
              <button
                v-if="item.status !== 'published'"
                type="button"
                class="publish-action"
                @click="setStatus(item, 'published')"
              >
                发布
              </button>
              <button v-else type="button" class="withdraw-action" @click="setStatus(item, 'withdrawn')">
                撤下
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
            <button type="button" class="secondary-button" @click="editingId = null">取消</button>
            <button type="submit" class="sync-button" :disabled="saving">
              {{ saving ? '保存中…' : '保存修改' }}
            </button>
            <button
              v-if="item.status !== 'published'"
              type="button"
              class="publish-action"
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
        <p v-else class="article-empty">这篇消息暂时没有可显示的正文，请阅读官网原文。</p>
        <footer class="article-footer">
          <a class="original-link" :href="viewing.source_url" target="_blank" rel="noopener noreferrer">
            阅读官网原文 <AppIcon name="upload-cloud" :size="14" />
          </a>
        </footer>
      </div>
    </BaseModal>

    <nav v-if="total > pageSize" class="pagination" aria-label="分页">
      <button type="button" :disabled="page <= 1" @click="pageChange(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ Math.ceil(total / pageSize) }} 页 · 共 {{ total }} 条</span>
      <button type="button" :disabled="page >= Math.ceil(total / pageSize)" @click="pageChange(page + 1)">
        下一页
      </button>
    </nav>
  </main>
</template>

<style scoped>
.news-page {
  width: min(100% - 40px, 1040px);
  margin: 0 auto;
  padding: 34px 0 64px;
  color: var(--color-text);
}
.news-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 28px;
}
.eyebrow {
  margin: 0 0 8px;
  color: var(--color-primary);
  font-size: var(--text-sm);
  font-weight: 650;
  letter-spacing: 0.04em;
}
h1 {
  margin: 0;
  font-size: clamp(28px, 4vw, 38px);
  letter-spacing: -0.03em;
}
.heading-copy {
  margin: 9px 0 0;
  color: var(--color-text-muted);
}
.sync-button,
.publish-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 42px;
  padding: 0 16px;
  border: 0;
  border-radius: var(--radius-md);
  background: var(--color-primary);
  color: white;
  font-weight: 600;
  cursor: pointer;
}
.sync-button:disabled,
.publish-action:disabled {
  opacity: 0.55;
  cursor: wait;
}
.admin-status {
  display: grid;
  grid-template-columns: repeat(3, minmax(90px, 0.5fr)) minmax(220px, 2fr);
  gap: 14px;
  margin-bottom: 22px;
  padding: 17px 20px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}
.admin-status div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}
.admin-status strong {
  color: var(--color-text);
  font-size: 20px;
}
.admin-status .sync-meta {
  justify-content: center;
  align-items: flex-end;
}
.admin-status .sync-meta strong {
  font-size: var(--text-xs);
  font-weight: 500;
}
.notice-message,
.error-message {
  padding: 12px 16px;
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
}
.notice-message {
  background: var(--color-success-bg);
  color: var(--color-success);
}
.error-message {
  background: var(--color-error-bg);
  color: var(--color-error);
}
.news-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin: 28px 0 18px;
}
.category-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.category-tabs button {
  padding: 9px 13px;
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
}
.category-tabs button.active {
  border-color: var(--color-border);
  background: var(--color-surface);
  color: var(--color-primary);
  font-weight: 650;
  box-shadow: var(--shadow-sm);
}
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  width: min(280px, 100%);
  padding: 9px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: var(--color-surface);
  color: var(--color-text-muted);
}
.search-box input {
  width: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--color-text);
}
.news-list {
  display: grid;
  gap: 13px;
}
.news-card,
.state-card {
  padding: 22px 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-sm);
}
.news-card h2 {
  margin: 14px 0 8px;
  font-size: clamp(18px, 2.4vw, 21px);
  line-height: 1.5;
}
.news-card h2 a {
  color: inherit;
  text-decoration: none;
}
.news-card h2 a:hover {
  color: var(--color-primary);
}
.card-topline {
  display: flex;
  align-items: center;
  gap: 9px;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}
.card-topline time {
  margin-left: auto;
  white-space: nowrap;
}
.category-badge,
.status-badge {
  padding: 4px 9px;
  border-radius: var(--radius-full);
  background: var(--color-bg);
  color: var(--color-primary);
  font-weight: 600;
}
.category-notice {
  color: var(--color-warning);
  background: var(--color-warning-bg);
}
/* 讲座徽章保留自调的紫：`style.css` 里没有紫色令牌，改成 --color-info 会和默认
   （主色蓝）撞成一类，加令牌要改共享样式表。 */
.category-lecture {
  color: #6745b6;
  background: #f4f0ff;
}
.status-badge {
  color: var(--color-text-muted);
}
.status-published {
  color: var(--color-success);
  background: var(--color-success-bg);
}
.status-pending {
  color: var(--color-warning);
  background: var(--color-warning-bg);
}
.status-rejected {
  color: var(--color-error);
  background: var(--color-error-bg);
}
.news-summary {
  margin: 0;
  color: var(--color-text-muted);
  line-height: 1.75;
  white-space: pre-line;
}
.review-note {
  color: var(--color-warning);
  font-size: var(--text-xs);
}
.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 17px;
  padding-top: 14px;
  border-top: 1px solid var(--color-border);
}
.footer-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
}
.read-more {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--color-primary);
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
  color: var(--color-primary);
  font-size: var(--text-sm);
  text-decoration: none;
}
.article-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.article-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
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
  font-weight: 600;
}
.article-html :deep(a) {
  color: var(--color-primary);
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
  gap: 8px;
}
.admin-actions button,
.secondary-button,
.withdraw-action,
.edit-actions button:not(.sync-button):not(.publish-action) {
  padding: 7px 11px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
}
.admin-actions .publish-action {
  min-height: 34px;
  padding: 0 12px;
}
.admin-actions .withdraw-action {
  color: var(--color-error);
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
  gap: 12px;
}
.edit-actions {
  justify-content: flex-end;
  margin-top: 4px;
}
.state-card {
  display: grid;
  place-items: center;
  gap: 9px;
  min-height: 210px;
  color: var(--color-text-muted);
}
.empty-state strong {
  color: var(--color-text);
}
.empty-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 16px;
  background: var(--color-bg);
  color: var(--color-primary);
}
.pagination {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 18px;
  margin-top: 24px;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.pagination button {
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
}
.pagination button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
@media (max-width: 680px) {
  .news-page {
    width: min(100% - 26px, 1040px);
    padding-top: 24px;
  }
  .news-heading {
    align-items: flex-start;
    flex-direction: column;
    gap: 16px;
  }
  .admin-status {
    grid-template-columns: repeat(3, 1fr);
  }
  .admin-status .sync-meta {
    grid-column: 1 / -1;
    align-items: flex-start;
  }
  .news-toolbar {
    align-items: stretch;
    flex-direction: column-reverse;
  }
  .search-box {
    width: 100%;
  }
  .news-card,
  .state-card {
    padding: 17px;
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
  .pagination {
    gap: 9px;
    font-size: var(--text-xs);
  }
}
</style>
