<script setup>
/**
 * 特藏条目详情抽展。
 *
 * 为什么需要它
 *
 * 原页面的条目卡片是个静态 `<article>`：只显示题名/责任者/年代和 120 字摘要，
 * 没有任何点击入口。于是学者档案里最有价值的部分 —— 完整的 `content`
 * （学人档案里是全部论文列表）与抽取出的关系 —— 在界面上根本看不到。
 * 后端其实早就提供了 `GET /{id}` 与 `GET /{id}/triples`，只是没人调用。
 *
 * 展示顺序是按「读者想知道什么」排的
 *
 * 1) 标识信息（责任者/年代/载体/语种/类别）—— 一眼确认「是不是我要找的这个人」
 * 2) 关系 —— 从正文抽取的显式关系，带原文依据，可溯源
 * 3) 全文 —— 学者档案里这是全部论文列表，是本页最有价值的内容
 * 4) 来源链接与向量化状态 —— 数据从哪来、能不能被语义检索命中
 */
import { ref, watch } from 'vue'
import { extractErrorMessage } from '../../api/client'

import * as api from '../../api/specialCollection'
import AppIcon from '../common/AppIcon.vue'
import BaseModal from '../common/BaseModal.vue'
import { categoryLabel } from '../../utils/displayLabels'
import { evidenceOf } from '../../utils/tripleEvidence'

const props = defineProps({
  /** 要展示的条目 id；为空则不显示。 */
  itemId: { type: Number, default: null },
})

const emit = defineEmits(['close', 'focus-in-graph'])

const item = ref(null)
const triples = ref([])
const loading = ref(false)
const error = ref('')
const showAllTriples = ref(false)

function typeLabel(value) {
  return categoryLabel(value) || '特藏资料'
}

/** content 可能是很长的论文列表，按行渲染成列表比一大段文字好读。 */
const contentLines = ref([])

function splitContent(text) {
  return String(text || '')
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
}

async function load(id) {
  if (!id) {
    item.value = null
    return
  }
  loading.value = true
  error.value = ''
  triples.value = []
  showAllTriples.value = false
  try {
    // 两个请求互不依赖，并行取；triples 失败不该让整个详情打不开。
    const [detail, rels] = await Promise.all([api.getItem(id), api.getItemTriples(id).catch(() => [])])
    item.value = detail
    triples.value = Array.isArray(rels) ? rels : []
    contentLines.value = splitContent(detail?.content)
  } catch (e) {
    error.value = extractErrorMessage(e, '加载详情失败')
    item.value = null
  } finally {
    loading.value = false
  }
}

watch(() => props.itemId, load, { immediate: true })

const VISIBLE_TRIPLES = 12
</script>

<template>
  <BaseModal v-if="itemId" align="right" :title="item?.title || '加载中…'" @close="emit('close')">
    <template #header>
      <header class="drawer-head">
        <h3>{{ item?.title || '加载中…' }}</h3>
        <button class="icon-btn" type="button" title="关闭" aria-label="关闭" @click="emit('close')">
          <AppIcon name="x" :size="16" />
        </button>
      </header>
    </template>

    <p v-if="error" class="error">{{ error }}</p>
    <p v-else-if="loading" class="muted pad">加载中…</p>

    <div v-else-if="item" class="drawer-body">
      <div class="badges">
        <span class="idd-badge">{{ typeLabel(item.collection_type) }}</span>
        <span v-if="item.status" class="idd-badge">{{ item.status }}</span>
        <span v-if="item.is_vectorized" class="idd-badge ok">已索引</span>
        <span v-else class="idd-badge warn">未索引（语义检索命中不到）</span>
      </div>

      <!-- 1) 标识信息 -->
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
        <template v-if="item.keywords && item.keywords.length">
          <dt>关键词</dt>
          <dd>
            <span v-for="k in item.keywords" :key="k" class="tag">{{ k }}</span>
          </dd>
        </template>
      </dl>

      <p v-if="item.description" class="desc">{{ item.description }}</p>

      <!-- 2) 关系 -->
      <section class="block">
        <h4>
          <AppIcon name="target" :size="14" /> 抽取出的关系
          <span class="muted">（{{ triples.length }} 条）</span>
        </h4>
        <p v-if="!triples.length" class="muted small">
          还没有关系。可在「特藏资源」里对该条目执行「重新抽取关系」。
        </p>
        <ul v-else class="triples">
          <li v-for="(t, i) in triples.slice(0, showAllTriples ? triples.length : VISIBLE_TRIPLES)" :key="i">
            <span class="triple-head">
              <b>{{ t.subject }}</b>
              <em>{{ t.predicate }}</em>
              <b>{{ t.object }}</b>
            </span>
            <span v-if="evidenceOf(t)" class="evidence">依据：{{ evidenceOf(t) }}</span>
          </li>
        </ul>
        <button
          v-if="triples.length > VISIBLE_TRIPLES"
          class="btn btn-secondary btn-sm"
          @click="showAllTriples = !showAllTriples"
        >
          {{ showAllTriples ? '收起' : `展开其余 ${triples.length - VISIBLE_TRIPLES} 条` }}
        </button>
        <button
          v-if="item.creator"
          class="btn btn-secondary btn-sm"
          @click="emit('focus-in-graph', `person:${item.creator}`)"
        >
          <AppIcon name="target" :size="13" /> 在图谱中聚焦 {{ item.creator }}
        </button>
      </section>

      <!-- 3) 全文 -->
      <section class="block">
        <h4>
          <AppIcon name="file-text" :size="14" /> 档案全文
          <span class="muted">（{{ contentLines.length }} 段 / {{ (item.content || '').length }} 字）</span>
        </h4>
        <p v-if="!contentLines.length" class="muted small">该条目没有正文。</p>
        <ol v-else class="content">
          <li v-for="(line, i) in contentLines" :key="i">{{ line }}</li>
        </ol>
      </section>

      <!-- 4) 来源 -->
      <section v-if="item.source_url" class="block">
        <h4><AppIcon name="info" :size="14" /> 来源</h4>
        <a :href="item.source_url" target="_blank" rel="noreferrer">{{ item.source_url }}</a>
      </section>
    </div>
  </BaseModal>
</template>

<style scoped>
.drawer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4);
  border-bottom: 1px solid var(--color-border-light);
}
.drawer-head h3 {
  margin: 0;
  font-size: 16px;
  line-height: 1.5;
  /* flex 子项默认 `min-width: auto`，长标题会把关闭按钮挤出可视区 ——
     按钮看不见自然就「点了没反应」。允许收缩并换行。 */
  min-width: 0;
  overflow-wrap: anywhere;
}
.icon-btn {
  background: none;
  border: none;
  cursor: pointer;
  color: var(--color-text-muted);
  display: inline-flex;
  flex-shrink: 0;
}
.drawer-body {
  padding: var(--space-4);
  overflow-y: auto;
}
.badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: var(--space-3);
}
/* 抽屉里的小片是「描边 + 按状态换描边色」，与共享的 `.badge`（语义色实心胶囊）
   形状不同，所以另起页面内的名字。`display` / `align-items` / `font-weight`
   原先是从共享那条继承来的，改名后拿不到了，必须自己补齐以保持原有外观。 */
.idd-badge {
  display: inline-flex;
  align-items: center;
  font-weight: 500;
  font-size: 11.5px;
  padding: 2px 9px;
  border-radius: 10px;
  background: var(--color-bg);
  border: 1px solid var(--color-border-light);
  color: var(--color-text-secondary);
}
.idd-badge.ok {
  color: var(--color-success);
  border-color: var(--color-success);
}
.idd-badge.warn {
  color: var(--color-warning);
  border-color: var(--color-warning);
}
.fields {
  display: grid;
  grid-template-columns: 66px 1fr;
  gap: 6px var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--text-sm);
}
.fields dt {
  color: var(--color-text-muted);
}
.fields dd {
  margin: 0;
}
.tag {
  display: inline-block;
  font-size: 11.5px;
  padding: 1px 8px;
  margin: 0 4px 4px 0;
  border-radius: 9px;
  background: var(--color-bg);
  color: var(--color-text-secondary);
}
.desc {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.75;
  margin: 0 0 var(--space-3);
}
.block {
  border-top: 1px solid var(--color-border-light);
  padding-top: var(--space-3);
  margin-top: var(--space-3);
}
.block h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 var(--space-2);
  font-size: 13.5px;
}
.block h4 .muted {
  font-weight: 400;
  font-size: 12px;
}
.triples {
  list-style: none;
  margin: 0 0 var(--space-2);
  padding: 0;
}
.triples li {
  padding: 7px 0;
  border-bottom: 1px solid var(--color-border-light);
  font-size: 13px;
}
.triple-head {
  display: block;
}
.triple-head em {
  font-style: normal;
  color: var(--color-primary);
  margin: 0 6px;
}
.evidence {
  display: block;
  font-size: 12px;
  color: var(--color-text-muted);
  margin-top: 3px;
  line-height: 1.6;
}
.content {
  margin: 0;
  padding-left: 22px;
  font-size: 13px;
  line-height: 1.85;
  color: var(--color-text-secondary);
  max-height: 420px;
  overflow-y: auto;
}
.content li {
  margin-bottom: 3px;
}
.block a {
  font-size: 12.5px;
  word-break: break-all;
  color: var(--color-primary);
}
/* .muted / .small 已提到 style.css（六个文件里的同一份） */
.pad {
  padding: var(--space-4);
}
.error {
  color: var(--color-error);
  padding: var(--space-4);
  font-size: var(--text-sm);
}
</style>
