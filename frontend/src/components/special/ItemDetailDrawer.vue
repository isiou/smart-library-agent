<script setup>
/**
 * 特藏条目详情抽展。
 *
 * 展示顺序按「读者想知道什么」排：
 *   1) 提要（责任者/年代/载体/语种/关键词）—— 一眼确认是不是要找的这条
 *   2) 关系记录 —— 从正文抽取的显式关系，按谓词分组，带原文摘录
 *   3) 档案全文 —— 长文默认折叠，避免抽展里再套一层滚动条
 *   4) 来源与相邻条目 —— 数据从哪来，以及在本页列表里继续翻阅
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { extractErrorMessage } from '../../api/client'

import * as api from '../../api/specialCollection'
import AppIcon from '../common/AppIcon.vue'
import BaseModal from '../common/BaseModal.vue'
import { categoryLabel } from '../../utils/displayLabels'
import { formatDate } from '../../utils/format'
import { evidenceOf } from '../../utils/tripleEvidence'
import { safeExternalUrl } from '../../utils/url'

const props = defineProps({
  /** 要展示的条目 id；为空则不显示。 */
  itemId: { type: Number, default: null },
  /** 管理操作与索引状态只对管理员显示；由页面传入，组件不依赖全局登录态。 */
  isAdmin: { type: Boolean, default: false },
  /** 当前列表中的相邻条目，用于抽展内继续翻阅。 */
  prevItem: { type: Object, default: null },
  nextItem: { type: Object, default: null },
})

const emit = defineEmits(['close', 'focus-in-graph', 'focus-keyword', 'navigate', 'open-scholar'])

const item = ref(null)
const triples = ref([])
const triplesError = ref('')
const loading = ref(false)
const error = ref('')
const showAllTriples = ref(false)
const contentExpanded = ref(false)
const copyState = ref('idle')
let copyTimer = null

function typeLabel(value) {
  return categoryLabel(value) || '特藏资料'
}

const STATUS_LABEL = {
  completed: '已完成',
  published: '已发布',
  draft: '草稿',
  pending: '待处理',
  failed: '失败',
  archived: '已归档',
}
/** 「已发布」是常态，不占一个标签位；只有异常状态才提示。 */
const showStatus = computed(() => {
  const status = item.value?.status
  return Boolean(status) && !['completed', 'published'].includes(status)
})
/** 类别已经在页眉里，正文不再重复；只有异常状态与管理员索引状态需要标签。 */
const showBadges = computed(() => showStatus.value || props.isAdmin)
const statusLabel = computed(() => STATUS_LABEL[item.value?.status] || item.value?.status || '')

/** content 可能是很长的论文列表，按行渲染成列表比一大段文字好读。 */
const contentLines = ref([])

function splitContent(text) {
  return String(text || '')
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
}

const CONTENT_PREVIEW = 14
const hasMoreContent = computed(() => contentLines.value.length > CONTENT_PREVIEW)
const visibleContent = computed(() =>
  contentExpanded.value ? contentLines.value : contentLines.value.slice(0, CONTENT_PREVIEW),
)

/** 列表卡片只展示字符串关键词；详情里同样过滤，否则对象会渲染成 [object Object]。 */
const keywordTags = computed(() => {
  const words = Array.isArray(item.value?.keywords) ? item.value.keywords : []
  return words.filter((word) => typeof word === 'string' && word.trim())
})

const sourceUrl = computed(() => safeExternalUrl(item.value?.source_url))
const sourceHost = computed(() => {
  try {
    return new URL(sourceUrl.value).hostname
  } catch {
    return ''
  }
})

let loadSeq = 0

async function load(id) {
  if (!id) {
    item.value = null
    return
  }
  const ticket = ++loadSeq
  loading.value = true
  error.value = ''
  triples.value = []
  triplesError.value = ''
  showAllTriples.value = false
  contentExpanded.value = false
  copyState.value = 'idle'
  try {
    // 两个请求互不依赖，并行取；triples 失败不该让整个详情打不开。
    const [detail, rels] = await Promise.all([
      api.getItem(id),
      api.getItemTriples(id).catch((e) => {
        // 快速切换条目时，旧请求的失败不能写到新条目的关系区。
        if (ticket === loadSeq) triplesError.value = extractErrorMessage(e, '关系加载失败')
        return []
      }),
    ])
    if (ticket !== loadSeq) return
    item.value = detail
    triples.value = Array.isArray(rels) ? rels : []
    contentLines.value = splitContent(detail?.content)
  } catch (e) {
    if (ticket === loadSeq) {
      error.value = extractErrorMessage(e, '加载详情失败')
      item.value = null
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

watch(() => props.itemId, load, { immediate: true })

const VISIBLE_TRIPLES = 12

const visibleTriples = computed(() =>
  triples.value.slice(0, showAllTriples.value ? triples.value.length : VISIBLE_TRIPLES),
)

/** 同一谓词合并成一组：一份档案里往往有十几条「发表」，平铺后很难扫。 */
const tripleGroups = computed(() => {
  const groups = new Map()
  for (const triple of visibleTriples.value) {
    const predicate = triple.predicate || '关联'
    if (!groups.has(predicate)) groups.set(predicate, [])
    groups.get(predicate).push(triple)
  }
  return Array.from(groups, ([predicate, items]) => ({ predicate, items }))
})

async function copyLink() {
  try {
    // 复制条目的规范地址，而不是当前页面地址：从展览页 / 管理页打开时，
    // `location.href` 指向的是展览或管理界面，不是这条档案。
    const base = String(import.meta.env.BASE_URL || '/').replace(/\/$/, '')
    const url = new URL(`${base}/special`, window.location.origin)
    url.searchParams.set('tab', 'items')
    url.searchParams.set('item', String(props.itemId))
    await navigator.clipboard.writeText(url.toString())
    copyState.value = 'done'
  } catch {
    copyState.value = 'fail'
  }
  clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    copyState.value = 'idle'
  }, 1600)
}

onBeforeUnmount(() => clearTimeout(copyTimer))
</script>

<template>
  <BaseModal
    v-if="itemId"
    align="right"
    panel-class="dh-modal"
    :title="item?.title || '正在载入档案'"
    @close="emit('close')"
  >
    <template #header>
      <header class="drawer-head">
        <div class="head-copy">
          <p class="drawer-eyebrow">
            <span>{{ item ? typeLabel(item.collection_type) : '特藏档案' }}</span>
            <span v-if="item?.creator">· {{ item.creator }}</span>
          </p>
          <h3>{{ item?.title || '正在载入档案…' }}</h3>
        </div>
        <div class="head-actions">
          <button
            class="icon-btn"
            type="button"
            :title="copyState === 'done' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制链接'"
            aria-label="复制链接"
            @click="copyLink"
          >
            <AppIcon :name="copyState === 'done' ? 'check-circle' : 'clipboard-list'" :size="16" />
          </button>
          <button class="icon-btn" type="button" title="关闭" aria-label="关闭" @click="emit('close')">
            <AppIcon name="x" :size="16" />
          </button>
        </div>
      </header>
    </template>

    <div v-if="loading" class="drawer-body">
      <div class="sk sk-badge"></div>
      <div class="sk sk-title"></div>
      <div class="sk sk-line"></div>
      <div class="sk sk-line"></div>
      <div class="sk sk-line short"></div>
    </div>

    <p v-else-if="error" class="error">{{ error }}</p>

    <div v-else-if="item" class="drawer-body">
      <div v-if="showBadges" class="badges">
        <span v-if="showStatus" class="idd-badge">{{ statusLabel }}</span>
        <span v-if="isAdmin && item.is_vectorized" class="idd-badge ok">已建立语义索引</span>
        <span v-else-if="isAdmin" class="idd-badge warn">未建立语义索引</span>
      </div>
      <p v-if="item.status === 'archived'" class="archive-note">
        归档于 {{ formatDate(item.archived_at, { empty: '时间未记录' }) }}
        <template v-if="item.archive_reason"> · {{ item.archive_reason }}</template>
        <template v-if="item.has_content_archive"> · 已保留归档前原文</template>
      </p>

      <!-- 学人条目的完整档案（论文 / 机构 / 合作网络）在独立页面；
           抽展里给出明确入口，而不是让读者自己发现换页。 -->
      <button
        v-if="item.is_scholar"
        class="btn btn-sm scholar-entry"
        type="button"
        @click="emit('open-scholar', item)"
      >
        <AppIcon name="user" :size="13" /> 查看学人档案
        <span class="scholar-entry-hint">论文 · 机构 · 合作网络</span>
      </button>

      <dl class="fields">
        <template v-if="item.creator">
          <dt>责任者</dt>
          <dd>{{ item.creator }}</dd>
        </template>
        <template v-if="item.era">
          <dt>年代</dt>
          <dd>{{ item.era }}</dd>
        </template>
        <template v-if="item.carrier">
          <dt>载体</dt>
          <dd>{{ item.carrier }}</dd>
        </template>
        <template v-if="item.language">
          <dt>语种</dt>
          <dd>{{ item.language }}</dd>
        </template>
      </dl>

      <p v-if="item.description" class="summary">{{ item.description }}</p>

      <div v-if="keywordTags.length" class="keyword-row">
        <span class="keyword-label">关键词</span>
        <button
          v-for="word in keywordTags"
          :key="word"
          class="tag tag-button"
          type="button"
          @click="emit('focus-keyword', word)"
        >
          {{ word }}
        </button>
      </div>

      <section class="block">
        <div class="block-head">
          <h4>
            <AppIcon name="target" :size="14" /> 关系记录
            <span class="count">{{ triples.length }} 条</span>
          </h4>
          <button
            v-if="item.creator"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="emit('focus-in-graph', item.creator)"
          >
            <AppIcon name="target" :size="13" /> 图谱查看 {{ item.creator }}
          </button>
        </div>
        <p v-if="triplesError" class="muted small">{{ triplesError }}</p>
        <p v-else-if="!triples.length" class="muted small">
          暂无关系记录<template v-if="isAdmin">，可在「档案管理」中重建关系</template>
        </p>
        <template v-else>
          <div v-for="group in tripleGroups" :key="group.predicate" class="triple-group">
            <p class="triple-predicate">
              {{ group.predicate }}<em>{{ group.items.length }}</em>
            </p>
            <ul class="triples">
              <li v-for="(t, i) in group.items" :key="`${group.predicate}-${i}`">
                <span class="triple-head">
                  <button class="entity-link" type="button" @click="emit('focus-in-graph', t.subject)">
                    {{ t.subject }}
                  </button>
                  <span class="triple-arrow">→</span>
                  <button class="entity-link" type="button" @click="emit('focus-in-graph', t.object)">
                    {{ t.object }}
                  </button>
                </span>
                <span v-if="evidenceOf(t)" class="evidence">原文：{{ evidenceOf(t) }}</span>
              </li>
            </ul>
          </div>
          <button
            v-if="triples.length > VISIBLE_TRIPLES"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="showAllTriples = !showAllTriples"
          >
            {{ showAllTriples ? '收起关系' : `展开其余 ${triples.length - VISIBLE_TRIPLES} 条` }}
          </button>
        </template>
      </section>

      <section class="block">
        <h4>
          <AppIcon name="file-text" :size="14" /> 档案全文
          <span class="count">{{ contentLines.length }} 段 · {{ (item.content || '').length }} 字</span>
        </h4>
        <p v-if="!contentLines.length" class="muted small">该条目没有正文</p>
        <template v-else>
          <ol class="content" :class="{ collapsed: !contentExpanded && hasMoreContent }">
            <li v-for="(line, i) in visibleContent" :key="i">{{ line }}</li>
          </ol>
          <button
            v-if="hasMoreContent"
            class="btn btn-secondary btn-sm content-toggle"
            type="button"
            @click="contentExpanded = !contentExpanded"
          >
            {{ contentExpanded ? '收起全文' : `展开全文（共 ${contentLines.length} 段）` }}
          </button>
        </template>
      </section>

      <section v-if="sourceUrl" class="block">
        <h4><AppIcon name="info" :size="14" /> 来源</h4>
        <a :href="sourceUrl" target="_blank" rel="noopener noreferrer" class="source-link">
          <span class="source-host">{{ sourceHost || '外部来源' }}</span>
          <span class="source-url">{{ item.source_url }}</span>
          <span class="source-open">打开原文 ↗</span>
        </a>
      </section>
    </div>

    <nav v-if="prevItem || nextItem" class="drawer-nav">
      <button v-if="prevItem" class="nav-item" type="button" @click="emit('navigate', prevItem)">
        <span>上一条</span>
        <strong>{{ prevItem.title }}</strong>
      </button>
      <span v-else></span>
      <button v-if="nextItem" class="nav-item next" type="button" @click="emit('navigate', nextItem)">
        <span>下一条</span>
        <strong>{{ nextItem.title }}</strong>
      </button>
    </nav>
  </BaseModal>
</template>

<style scoped>
.drawer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-shrink: 0;
  padding: var(--space-4);
  background: var(--dh-surface);
  border-bottom: 1px solid var(--dh-line);
}
.head-copy {
  min-width: 0;
}
.drawer-eyebrow {
  margin: 0 0 3px;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  letter-spacing: 0.06em;
}
.drawer-head h3 {
  margin: 0;
  font-size: var(--text-body-md);
  line-height: 1.5;
  /* flex 子项默认 `min-width: auto`，长标题会把关闭按钮挤出可视区。 */
  min-width: 0;
  overflow-wrap: anywhere;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: var(--radius-full);
  background: none;
  color: var(--dh-ink-soft);
  cursor: pointer;
}
.icon-btn:hover {
  background: var(--dh-surface-2);
  color: var(--dh-ink);
}
.drawer-body {
  flex: 1;
  min-height: 0;
  padding: var(--space-4);
  overflow-y: auto;
}
/* 学人档案入口：主按钮 + 一行说明，放在著录字段之前让动线第一眼可见 */
.scholar-entry {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  margin: 0 0 var(--space-4);
}

.scholar-entry-hint {
  margin-left: auto;
  font-size: var(--text-xs);
  font-weight: var(--weight-regular);
  opacity: 0.82;
}
.badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: var(--space-3);
}
/* 抽屉里的小片是「描边 + 按状态换描边色」，与共享的 `.badge`（语义色实心胶囊）
   形状不同，所以另起页面内的名字。 */
.idd-badge {
  display: inline-flex;
  align-items: center;
  font-weight: var(--weight-medium);
  font-size: var(--text-2xs);
  padding: 2px 9px;
  border-radius: var(--radius-lg);
  background: var(--dh-surface-2);
  border: 1px solid var(--dh-line);
  color: var(--dh-ink-soft);
}
.idd-badge.ok {
  color: var(--color-success-text);
  border-color: var(--color-success-text);
}
.idd-badge.warn {
  color: var(--color-warning-text);
  border-color: var(--color-warning-text);
}
.archive-note {
  margin: var(--space-2) 0 var(--space-4);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
  font-size: var(--text-xs);
  line-height: 1.6;
}
.fields {
  display: grid;
  grid-template-columns: 66px 1fr;
  gap: 6px var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--text-sm);
}
.fields dt {
  color: var(--dh-ink-soft);
}
.fields dd {
  margin: 0;
}
.summary {
  margin: 0 0 var(--space-3);
  padding: 10px 12px;
  border-left: 2px solid var(--dh-accent);
  background: var(--dh-surface-2);
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
  line-height: 1.75;
}
.keyword-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: var(--space-3);
}
.keyword-label {
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}
.tag {
  display: inline-block;
  font-size: var(--text-2xs);
  padding: 1px 8px;
  margin: 0 4px 4px 0;
  border-radius: var(--radius-md);
  background: var(--dh-surface-2);
  color: var(--dh-ink-soft);
}
.tag-button {
  border: 1px solid var(--dh-line);
  cursor: pointer;
}
.tag-button:hover {
  border-color: var(--dh-accent);
  color: var(--dh-accent);
}
.block {
  border-top: 1px solid var(--dh-line);
  padding-top: var(--space-3);
  margin-top: var(--space-3);
}
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: var(--space-2);
}
.block h4 {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 0 0 var(--space-2);
  font-size: var(--text-sm);
}
.block-head h4 {
  margin-bottom: 0;
}
.count {
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  font-weight: var(--weight-regular);
}
.triple-group + .triple-group {
  margin-top: 10px;
}
.triple-predicate {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 0;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
  letter-spacing: 0.04em;
}
.triple-predicate em {
  font-style: normal;
  opacity: 0.7;
}
.triples {
  list-style: none;
  margin: 0 0 var(--space-2);
  padding: 0;
}
.triples li {
  padding: 7px 0;
  border-bottom: 1px solid var(--dh-line);
  font-size: var(--text-sm);
}
.triples li:last-child {
  border-bottom: 0;
}
.triple-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px;
}
.triple-arrow {
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
}
.entity-link {
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  font-weight: var(--weight-semibold);
  color: var(--dh-ink);
  cursor: pointer;
}
.entity-link:hover {
  color: var(--dh-accent);
  text-decoration: underline;
}
.evidence {
  display: block;
  margin-top: 3px;
  color: var(--dh-ink-soft);
  font-size: var(--text-xs);
  line-height: 1.6;
}
.content {
  margin: 0;
  padding-left: 22px;
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
  line-height: 1.85;
}
.content.collapsed {
  max-height: 290px;
  overflow: hidden;
  -webkit-mask-image: linear-gradient(to bottom, #000 72%, transparent);
  mask-image: linear-gradient(to bottom, #000 72%, transparent);
}
.content li {
  margin-bottom: 3px;
}
.content-toggle {
  margin-top: 8px;
}
.source-link {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--dh-accent);
  text-decoration: none;
}
.source-link:hover {
  text-decoration: underline;
}
.source-host {
  font-weight: var(--weight-semibold);
}
.source-url {
  max-width: 100%;
  overflow-wrap: anywhere;
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
}
.source-open {
  font-size: var(--text-2xs);
}
.drawer-nav {
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: var(--space-2);
  flex-shrink: 0;
  padding: 10px var(--space-4);
  border-top: 1px solid var(--dh-line);
  background: var(--dh-surface);
}
.nav-item {
  display: grid;
  gap: 2px;
  max-width: 46%;
  padding: 6px 10px;
  border: 1px solid var(--dh-line);
  border-radius: var(--radius-md);
  background: var(--dh-surface);
  text-align: left;
  cursor: pointer;
}
.nav-item.next {
  margin-left: auto;
  text-align: right;
}
.nav-item span {
  color: var(--dh-ink-soft);
  font-size: var(--text-2xs);
}
.nav-item strong {
  overflow: hidden;
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nav-item:hover {
  border-color: var(--dh-accent);
}
.sk {
  display: block;
  border-radius: 2px;
  background: var(--dh-surface-2);
  animation: sk-pulse 1.2s ease-in-out infinite alternate;
}
.sk-badge {
  width: 58px;
  height: 18px;
}
.sk-title {
  width: 72%;
  height: 22px;
  margin: 14px 0 12px;
}
.sk-line {
  width: 100%;
  height: 12px;
  margin-bottom: 9px;
}
.sk-line.short {
  width: 62%;
}
@keyframes sk-pulse {
  from {
    opacity: 0.55;
  }
  to {
    opacity: 1;
  }
}
.error {
  color: var(--color-error-text);
  padding: var(--space-4);
  font-size: var(--text-sm);
}
</style>
