<script setup>
/** 线上展览编辑器 */
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'

import * as api from '../../api/specialCollection'
import { extractErrorMessage } from '../../api/client'
import AppIcon from '../common/AppIcon.vue'
import ConfirmDialog from '../common/ConfirmDialog.vue'
import ModalShell from '../common/ModalShell.vue'
import { safeExternalUrl } from '../../utils/url'

const props = defineProps({
  show: { type: Boolean, default: false },
  exhibitionId: { type: Number, default: null },
})

const emit = defineEmits(['close', 'saved'])

const SOURCE_KINDS = [
  { value: 'official', label: '官网' },
  { value: 'library', label: '图书馆' },
  { value: 'reference', label: '参考资料' },
  { value: 'external', label: '外部资源' },
]

const form = reactive({
  title: '',
  subtitle: '',
  period: '',
  curator: '',
  theme: '',
  description: '',
  narrative: '',
  tagsText: '',
  sections: [],
  stops: [],
  sources: [],
})

const loading = ref(false)
const saving = ref(false)
const error = ref('')
const loadFailed = ref(false)
const initialSnapshot = ref('')
const showDiscardConfirm = ref(false)
const stopQuery = ref('')
const stopResults = ref([])
const stopSearching = ref(false)
let loadSeq = 0
let searchTimer = null

const canAddSections = computed(() => form.sections.length < 20)
const canAddStops = computed(() => form.stops.length < 50)

/** 归一化Sections信息 */
function normalizeSections(sections) {
  const list = Array.isArray(sections) ? sections : []
  return list.map((section) => ({
    ...section,
    title: section?.title || '未命名章节',
    description: section?.description || '',
  }))
}

/**
 * 归一化Stops信息
 *
 * @param stops 参数值
 *
 * @returns 处理结果
 */
function normalizeStops(stops) {
  const list = Array.isArray(stops) ? stops : []
  return [...list]
    .sort((a, b) => (a.order || 0) - (b.order || 0))
    .map((stop) => ({
      item_id: Number(stop.item_id),
      title: stop.title || '',
      caption: stop.caption || '',
      section_index: Math.max(0, Number(stop.section_index || 0)),
      item_title: stop.item_title || stop.title || '',
    }))
}

/** 归一化Sources信息 */
function normalizeSources(sources) {
  return (Array.isArray(sources) ? sources : []).map((source) => ({
    label: source?.label || '',
    url: source?.url || '',
    kind: SOURCE_KINDS.some((k) => k.value === source?.kind) ? source.kind : 'reference',
  }))
}

const hasUnsavedChanges = computed(
  () => Boolean(initialSnapshot.value) && JSON.stringify(form) !== initialSnapshot.value,
)

/** snapshotForm信息 */
function snapshotForm() {
  return JSON.stringify(form)
}

/** request关闭信息 */
function requestClose() {
  if (saving.value) return
  if (hasUnsavedChanges.value) {
    showDiscardConfirm.value = true
    return
  }
  emit('close')
}

/** discard关闭信息 */
function discardAndClose() {
  showDiscardConfirm.value = false
  emit('close')
}

/**
 * fillForm信息
 *
 * @param data 参数值
 */
function fillForm(data) {
  form.title = data.title || ''
  form.subtitle = data.subtitle || ''
  form.period = data.period || ''
  form.curator = data.curator || ''
  form.theme = data.theme || ''
  form.description = data.description || ''
  form.narrative = data.narrative || ''
  form.tagsText = (data.tags || []).join('、')
  form.sections = normalizeSections(data.sections)
  form.stops = normalizeStops(data.stops)
  form.sources = normalizeSources(data.sources)
  initialSnapshot.value = snapshotForm()
}

/**
 * 加载信息
 */
async function load() {
  if (!props.show) return
  loadFailed.value = false
  if (!props.exhibitionId) return
  const ticket = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const data = await api.getExhibition(props.exhibitionId)
    if (ticket !== loadSeq) return
    fillForm(data)
  } catch (e) {
    if (ticket === loadSeq) {
      error.value = extractErrorMessage(e, '无法读取展览')
      // 读取失败时表单是空的，允许保存会用空 sections/stops 覆盖原展览
      loadFailed.value = true
    }
  } finally {
    if (ticket === loadSeq) loading.value = false
  }
}

watch(() => [props.show, props.exhibitionId], load, { immediate: true })

/** maxSection索引信息 */
function maxSectionIndex() {
  return Math.max(form.sections.length - 1, 0)
}

/** clampStops信息 */
function clampStops() {
  for (const stop of form.stops) {
    stop.section_index = Math.min(Math.max(Number(stop.section_index) || 0, 0), maxSectionIndex())
  }
}

/** addSection信息 */
function addSection() {
  form.sections.push({ title: `第 ${form.sections.length + 1} 章`, description: '', stop_orders: [] })
}

/** 移除Section信息 */
function removeSection(index) {
  // 编辑中的删除不会立即落库，取消整个编辑器即可还原；不额外弹确认
  const target = Math.max(index - 1, 0)
  form.sections.splice(index, 1)
  for (const stop of form.stops) {
    if (stop.section_index === index) stop.section_index = target
    else if (stop.section_index > index) stop.section_index -= 1
  }
  clampStops()
}

/** moveSection信息 */
function moveSection(index, delta) {
  const next = index + delta
  if (next < 0 || next >= form.sections.length) return
  const [section] = form.sections.splice(index, 1)
  form.sections.splice(next, 0, section)
  for (const stop of form.stops) {
    if (stop.section_index === index) stop.section_index = next
    else if (stop.section_index === next) stop.section_index = index
  }
}

/** add停止信息 */
function addStop(item) {
  if (form.stops.some((stop) => stop.item_id === item.id)) return
  form.stops.push({
    item_id: item.id,
    title: item.title || '',
    caption: '',
    section_index: 0,
    item_title: item.title || '',
  })
}

/** 移除停止信息 */
function removeStop(index) {
  form.stops.splice(index, 1)
}

/** move停止信息 */
function moveStop(index, delta) {
  const next = index + delta
  if (next < 0 || next >= form.stops.length) return
  const [stop] = form.stops.splice(index, 1)
  form.stops.splice(next, 0, stop)
}

/** addSource信息 */
function addSource() {
  form.sources.push({ label: '', url: '', kind: 'reference' })
}

/** 移除Source信息 */
function removeSource(index) {
  form.sources.splice(index, 1)
}

let stopSearchSeq = 0

// 行稳定标识：只用于 v-for 跟踪 DOM 复用，不进数据模型、不进保存 payload
const rowUids = new WeakMap()
let rowUidSeed = 0
/** rowUid信息 */
function rowUid(row) {
  let uid = rowUids.get(row)
  if (!uid) {
    rowUidSeed += 1
    uid = rowUidSeed
    rowUids.set(row, uid)
  }
  return uid
}

/**
 * 检索Stops信息
 */
function searchStops() {
  window.clearTimeout(searchTimer)
  const ticket = ++stopSearchSeq
  const q = stopQuery.value.trim()
  if (!q) {
    stopResults.value = []
    stopSearching.value = false
    return
  }
  searchTimer = window.setTimeout(async () => {
    if (ticket !== stopSearchSeq) return
    stopSearching.value = true
    error.value = ''
    try {
      const data = await api.searchItems({ q, page: 1, size: 8, include_content: false })
      if (ticket === stopSearchSeq) stopResults.value = data.items || []
    } catch (e) {
      if (ticket === stopSearchSeq) error.value = extractErrorMessage(e, '检索藏品失败')
    } finally {
      if (ticket === stopSearchSeq) stopSearching.value = false
    }
  }, 250)
}

/** validSourceUrl信息 */
function validSourceUrl(value) {
  return Boolean(safeExternalUrl(value))
}

onBeforeUnmount(() => {
  window.clearTimeout(searchTimer)
})

/**
 * 保存信息
 */
async function save() {
  if (!form.title.trim()) {
    error.value = '展览标题不能为空'
    return
  }
  const sources = form.sources.filter((source) => source.label.trim() || source.url.trim())
  const badSource = sources.find((source) => !validSourceUrl(source.url))
  if (badSource) {
    error.value = `来源「${badSource.label || '未命名'}」的链接必须是 http 或 https 地址`
    return
  }
  clampStops()
  if (form.stops.some((stop) => !stop.item_id)) {
    error.value = '有展项的藏品已被删除，请移除该展项或重新选择藏品后再保存'
    return
  }
  saving.value = true
  error.value = ''
  try {
    await api.updateExhibition(props.exhibitionId, {
      title: form.title.trim(),
      subtitle: form.subtitle.trim(),
      period: form.period.trim(),
      curator: form.curator.trim(),
      theme: form.theme.trim(),
      description: form.description.trim(),
      narrative: form.narrative.trim(),
      tags: form.tagsText
        .split(/[、,，]/)
        .map((tag) => tag.trim())
        .filter(Boolean),
      sections: form.sections.map((section) => ({
        ...section,
        title: String(section.title || '').trim() || '未命名章节',
        description: String(section.description || '').trim(),
      })),
      stops: form.stops.map((stop, index) => ({
        item_id: stop.item_id,
        title: stop.title.trim() || null,
        caption: stop.caption.trim() || null,
        section_index: stop.section_index,
        order: index,
      })),
      sources: sources.map((source) => ({
        label: source.label.trim(),
        url: source.url.trim(),
        kind: source.kind,
      })),
    })
    initialSnapshot.value = snapshotForm()
    emit('saved')
    emit('close')
  } catch (e) {
    error.value = extractErrorMessage(e, '保存展览失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ModalShell
    v-if="show"
    :show="true"
    title="编辑展览"
    max-width="980px"
    panel-class="dh-modal"
    @close="requestClose"
  >
    <p v-if="loading" class="muted">正在载入展览…</p>
    <div v-else class="editor">
      <p v-if="error" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ error }}</span>
        </span>
      </p>

      <section class="block">
        <h3>基本信息</h3>
        <div class="grid">
          <label class="wide">标题<input v-model="form.title" maxlength="200" /></label>
          <label>副题<input v-model="form.subtitle" maxlength="300" /></label>
          <label>年代 / 展期<input v-model="form.period" maxlength="100" /></label>
          <label>策展人<input v-model="form.curator" maxlength="100" /></label>
          <label>主题<input v-model="form.theme" maxlength="200" /></label>
        </div>
        <label>策展说明<textarea v-model="form.description" rows="3" maxlength="2000" /></label>
        <label>展览叙事<textarea v-model="form.narrative" rows="6" /></label>
        <label>标签<span class="hint">用顿号或逗号分隔</span><input v-model="form.tagsText" /></label>
      </section>

      <section class="block">
        <header class="block-head">
          <h3>章节</h3>
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            :disabled="!canAddSections"
            @click="addSection"
          >
            <AppIcon name="plus" :size="13" /> 新增章节
          </button>
        </header>
        <p v-if="!form.sections.length" class="muted small">未设置章节时，展项会归入「参观动线」。</p>
        <article v-for="(section, index) in form.sections" :key="rowUid(section)" class="row-card">
          <div class="row-top">
            <span class="row-index">第 {{ index + 1 }} 章</span>
            <div class="row-actions">
              <button
                class="icon-btn"
                type="button"
                aria-label="上移章节"
                :disabled="index === 0"
                @click="moveSection(index, -1)"
              >
                ↑
              </button>
              <button
                class="icon-btn"
                type="button"
                aria-label="下移章节"
                :disabled="index === form.sections.length - 1"
                @click="moveSection(index, 1)"
              >
                ↓
              </button>
              <button class="icon-btn" type="button" aria-label="删除章节" @click="removeSection(index)">
                <AppIcon name="trash2" :size="13" />
              </button>
            </div>
          </div>
          <label>章节标题<input v-model="section.title" maxlength="200" /></label>
          <label>章节说明<textarea v-model="section.description" rows="2" /></label>
        </article>
      </section>

      <section class="block">
        <header class="block-head">
          <h3>展项</h3>
          <span class="muted small">共 {{ form.stops.length }} 项，顺序即参观动线</span>
        </header>

        <div class="stop-search">
          <input
            v-model="stopQuery"
            type="search"
            placeholder="按题名或责任者检索藏品"
            aria-label="检索要加入展线的藏品"
            @input="searchStops"
          />
          <span v-if="stopSearching" class="muted small">检索中…</span>
        </div>
        <ul v-if="stopResults.length" class="search-results">
          <li v-for="item in stopResults" :key="item.id">
            <span>{{ item.title }}</span>
            <button
              class="btn btn-secondary btn-sm"
              type="button"
              :disabled="form.stops.some((stop) => stop.item_id === item.id) || !canAddStops"
              @click="addStop(item)"
            >
              {{ form.stops.some((stop) => stop.item_id === item.id) ? '已在展线' : '加入展线' }}
            </button>
          </li>
        </ul>

        <p v-if="!form.stops.length" class="muted small">还没有展项。发布前至少需要一项。</p>
        <article v-for="(stop, index) in form.stops" :key="stop.item_id" class="row-card">
          <div class="row-top">
            <span class="row-index">{{ index + 1 }}</span>
            <strong class="stop-title">{{ stop.item_title || stop.title || `藏品 ${stop.item_id}` }}</strong>
            <div class="row-actions">
              <button
                class="icon-btn"
                type="button"
                aria-label="上移展项"
                :disabled="index === 0"
                @click="moveStop(index, -1)"
              >
                ↑
              </button>
              <button
                class="icon-btn"
                type="button"
                aria-label="下移展项"
                :disabled="index === form.stops.length - 1"
                @click="moveStop(index, 1)"
              >
                ↓
              </button>
              <button class="icon-btn" type="button" aria-label="从展线移除" @click="removeStop(index)">
                <AppIcon name="trash2" :size="13" />
              </button>
            </div>
          </div>
          <div class="grid">
            <label>
              所属章节
              <select v-model.number="stop.section_index" :disabled="!form.sections.length">
                <option v-for="(section, si) in form.sections" :key="si" :value="si">
                  第 {{ si + 1 }} 章 · {{ section.title }}
                </option>
                <option v-if="!form.sections.length" :value="0">默认动线</option>
              </select>
            </label>
            <label>展项题名（可选）<input v-model="stop.title" maxlength="200" /></label>
          </div>
          <label>展项说明<textarea v-model="stop.caption" rows="2" /></label>
        </article>
      </section>

      <section class="block">
        <header class="block-head">
          <h3>来源</h3>
          <button class="btn btn-secondary btn-sm" type="button" @click="addSource">新增来源</button>
        </header>
        <p v-if="!form.sources.length" class="muted small">
          来源链接会展示在展览页，必须是真实可访问的地址。
        </p>
        <article v-for="(source, index) in form.sources" :key="rowUid(source)" class="row-card">
          <div class="grid source-grid">
            <label>名称<input v-model="source.label" maxlength="120" /></label>
            <label>
              类型
              <select v-model="source.kind">
                <option v-for="kind in SOURCE_KINDS" :key="kind.value" :value="kind.value">
                  {{ kind.label }}
                </option>
              </select>
            </label>
            <label class="wide">链接<input v-model="source.url" placeholder="https://" /></label>
          </div>
          <button class="btn btn-ghost-danger btn-sm" type="button" @click="removeSource(index)">
            移除来源
          </button>
        </article>
      </section>
    </div>

    <template #footer>
      <button class="btn btn-secondary" type="button" :disabled="saving" @click="requestClose">取消</button>
      <button class="btn btn-primary" type="button" :disabled="saving || loading || loadFailed" @click="save">
        {{ saving ? '保存中…' : '保存修改' }}
      </button>
    </template>
  </ModalShell>

  <ConfirmDialog
    :show="showDiscardConfirm"
    title="放弃未保存修改"
    message="章节、展项或叙事还有未保存的修改，关闭后这些内容会丢失。确定放弃吗？"
    tone="danger"
    confirm-label="放弃修改"
    @confirm="discardAndClose"
    @cancel="showDiscardConfirm = false"
  />
</template>

<style scoped>
.editor {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}

.block {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding-bottom: var(--space-4);
  border-bottom: 1px solid var(--color-border);
}

.block:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.block h3 {
  margin: 0;
  font-size: var(--text-base);
}

.block-head,
.row-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.grid .wide {
  grid-column: 1 / -1;
}

label {
  display: flex;
  flex-direction: column;
  gap: 5px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

input,
textarea,
select {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
}

textarea {
  resize: vertical;
}

.hint {
  margin-left: var(--space-1);
  color: var(--color-text-muted);
}

.row-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
}

.row-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 26px;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: var(--dh-radius);
  background: none;
  color: var(--dh-ink-soft);
  font-size: var(--text-sm);
  cursor: pointer;
}

.icon-btn:hover:not(:disabled) {
  background: var(--dh-surface-2);
  color: var(--dh-ink);
}

.icon-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.stop-title {
  flex: 1;
  min-width: 0;
  font-size: var(--text-sm);
}

.stop-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.search-results {
  list-style: none;
  margin: 0;
  padding: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.search-results li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 8px 10px;
  font-size: var(--text-sm);
}

.search-results li + li {
  border-top: 1px solid var(--color-border-light);
}

@media (max-width: 640px) {
  .grid {
    grid-template-columns: 1fr;
  }

  .block-head,
  .row-top {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}
</style>
