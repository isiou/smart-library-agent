<script setup>
/**
 * 活动中心。
 *
 * 学生只读，管理员可增删改与同步。三种来源（手动 / 公众号批量导入 / 公众号同步）
 * 写的是同一张表，所以这里只按「状态」和「时间」区分，不按来源区分展示。
 *
 * 一个刻意的设计：管理员默认能看到草稿。抓取导入的活动一律先入草稿，
 * 因为正文里的时间地点是正则抽的、会抽错；如果草稿在列表里不可见，
 * 管理员就没有入口去核对它们，草稿会永远堆积。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'

import * as api from '../api/activities'
import { extractErrorMessage } from '../api/client'
import AppIcon from '../components/common/AppIcon.vue'
import { useAuthStore } from '../stores/auth'
import { sourceLabel } from '../utils/displayLabels'
import { formatDate, formatDateTime } from '../utils/format'

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const items = ref([])
const stats = ref({})
const total = ref(0)
const loading = ref(false)
const error = ref('')
const notice = ref('')

const filters = reactive({ when: 'upcoming', kind: '', q: '' })
const KINDS = ['讲座', '展览', '读书会', '培训', '竞赛', '其他']
const WHEN_TABS = [
  { value: 'upcoming', label: '即将开始' },
  { value: 'ongoing', label: '进行中' },
  { value: 'past', label: '往期' },
  { value: '', label: '全部' },
]

// 详情
const detail = ref(null)

// 编辑
const showEditor = ref(false)
const editing = ref(null)
const saving = ref(false)
const editorError = ref('')
const blankForm = () => ({
  title: '',
  summary: '',
  content: '',
  start_at: '',
  end_at: '',
  location: '',
  organizer: '',
  kind: '讲座',
  registration_url: '',
  status: 'published',
})
const form = reactive(blankForm())

// 同步
const showSync = ref(false)
const syncMode = ref('urls')
const urlText = ref('')
const syncResult = ref(null)
const syncing = ref(false)
const syncError = ref('')
const wechatStatus = ref(null)
const syncForm = reactive({ account: '', limit: 10 })

// AI 整理
const refining = ref(false)
const refineResult = ref(null)
const refineError = ref('')

const REFINE_LABEL = {
  pending: '待整理',
  running: '整理中',
  done: '已整理',
  failed: '整理失败',
  skipped: '无需整理',
}

/** 哪些字段的原文依据没通过校验 —— 这些要重点核对。 */
function unverifiedFields(item) {
  const verified = item.field_verified
  if (!verified) return []
  return Object.entries(verified)
    .filter(([, ok]) => !ok)
    .map(([field]) => FIELD_LABEL[field] || field)
}

const FIELD_LABEL = {
  start_at: '开始时间',
  end_at: '结束时间',
  location: '地点',
  organizer: '主办方',
}

function evidenceOf(item, field) {
  return (item.field_evidence || {})[field] || ''
}

function confidenceOf(item, field) {
  return (item.field_confidence || {})[field] || ''
}

function confidenceLabel(level) {
  return { high: '高', medium: '中', low: '低' }[level] || level
}

async function refineOne(item) {
  refining.value = true
  refineError.value = ''
  refineResult.value = null
  try {
    const res = await api.refineActivity(item.id)
    refineResult.value = res
    notice.value = res.status === 'done' ? 'AI 整理完成' : `AI 整理未完成：${res.reason || res.status}`
    // 重新拉取，让详情里显示整理后的字段与依据
    const fresh = await api.getActivity(item.id)
    detail.value = fresh
    await load()
  } catch (err) {
    refineError.value = extractErrorMessage(err, 'AI 整理失败')
  } finally {
    refining.value = false
  }
}

async function refinePending() {
  refining.value = true
  refineError.value = ''
  refineResult.value = null
  try {
    const res = await api.refineActivities({})
    refineResult.value = res
    notice.value = `AI 整理：完成 ${res.done} 条，失败 ${res.failed} 条，跳过 ${res.skipped} 条`
    await load()
  } catch (err) {
    refineError.value = extractErrorMessage(err, '批量整理失败')
  } finally {
    refining.value = false
  }
}

/** 详情与列表的空值时间：截到分钟；缺失时沿用活动页的「时间待定」。 */
function fmt(dt) {
  return dt ? formatDateTime(dt) : '时间待定'
}

/** 卡片日块：返回 YYYY-MM-DD，模板再取后两位显示日。 */
function dayOf(dt) {
  return formatDate(dt)
}

function monthOf(dt) {
  if (!dt) return '—'
  const m = String(dt).slice(5, 7)
  return `${Number(m)}月`
}

function whenLabel(item) {
  if (!item.start_at) return '时间待定'
  const now = Date.now()
  const start = new Date(item.start_at).getTime()
  const end = item.end_at ? new Date(item.end_at).getTime() : start + 86400000
  if (start > now) return '即将开始'
  if (end < now) return '已结束'
  return '进行中'
}

function statusLabel(s) {
  return { published: '已发布', draft: '草稿', cancelled: '已取消' }[s] || s
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const data = await api.listActivities({
      when: filters.when,
      kind: filters.kind,
      q: filters.q,
      includeUnpublished: isAdmin.value,
      size: 50,
    })
    items.value = data.items
    total.value = data.total
    stats.value = data.stats || {}
  } catch (err) {
    error.value = extractErrorMessage(err, '加载活动失败')
  } finally {
    loading.value = false
  }
}

function openDetail(item) {
  detail.value = item
}

/** 切换时间筛选。写成方法而不是内联多语句 —— 见 AGENTS.md §7.3 的 Prettier 陷阱。 */
function switchWhen(value) {
  filters.when = value
  load()
}

/** 从详情切到编辑：先关详情再开编辑。同样不能写成内联多语句。 */
function editFromDetail(item) {
  detail.value = null
  openEditor(item)
}

function openEditor(item) {
  editing.value = item || null
  editorError.value = ''
  Object.assign(form, blankForm())
  if (item) {
    Object.assign(form, {
      title: item.title || '',
      summary: item.summary || '',
      content: item.content || '',
      // datetime-local 需要 'YYYY-MM-DDTHH:mm'
      start_at: item.start_at ? String(item.start_at).slice(0, 16) : '',
      end_at: item.end_at ? String(item.end_at).slice(0, 16) : '',
      location: item.location || '',
      organizer: item.organizer || '',
      kind: item.kind || '讲座',
      registration_url: item.registration_url || '',
      status: item.status || 'published',
    })
  }
  showEditor.value = true
}

async function save() {
  if (!form.title.trim()) {
    editorError.value = '标题不能为空'
    return
  }
  saving.value = true
  editorError.value = ''
  try {
    const payload = { ...form }
    // 空字符串会被后端当作有效值；时间字段留空要显式传 null。
    for (const key of ['start_at', 'end_at']) {
      payload[key] = payload[key] ? payload[key] : null
    }
    if (editing.value) {
      await api.updateActivity(editing.value.id, payload)
      notice.value = '已保存'
    } else {
      await api.createActivity(payload)
      notice.value = '已新增活动'
    }
    showEditor.value = false
    await load()
  } catch (err) {
    editorError.value = extractErrorMessage(err, '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(item) {
  if (!window.confirm(`确定删除「${item.title}」？`)) return
  try {
    await api.deleteActivity(item.id)
    notice.value = '已删除'
    detail.value = null
    await load()
  } catch (err) {
    error.value = extractErrorMessage(err, '删除失败')
  }
}

async function publish(item) {
  try {
    await api.updateActivity(item.id, { status: 'published' })
    notice.value = '已发布'
    detail.value = null
    await load()
  } catch (err) {
    error.value = extractErrorMessage(err, '发布失败')
  }
}

async function openSync() {
  showSync.value = true
  syncResult.value = null
  syncError.value = ''
  if (!wechatStatus.value) {
    try {
      wechatStatus.value = await api.getWechatStatus()
    } catch {
      wechatStatus.value = null
    }
  }
}

async function runImport() {
  const urls = urlText.value
    .split(/[\n\s,，]+/)
    .map((u) => u.trim())
    .filter(Boolean)
  if (!urls.length) {
    syncError.value = '请至少粘贴一个链接'
    return
  }
  syncing.value = true
  syncError.value = ''
  syncResult.value = null
  try {
    syncResult.value = await api.importActivityUrls(urls)
    await load()
  } catch (err) {
    syncError.value = extractErrorMessage(err, '导入失败')
  } finally {
    syncing.value = false
  }
}

async function runWechatSync() {
  syncing.value = true
  syncError.value = ''
  syncResult.value = null
  try {
    syncResult.value = await api.syncWechatActivities({ ...syncForm })
    await load()
  } catch (err) {
    syncError.value = extractErrorMessage(err, '同步失败')
  } finally {
    syncing.value = false
  }
}

/**
 * Esc 关掉当前最上面那一层。详情与编辑不会同时开着（`editFromDetail` 先关详情），
 * 同步弹窗是独立的一层，所以判定顺序是 同步 -> 编辑 -> 详情。
 */
function closeTopmostDialog() {
  if (showSync.value) showSync.value = false
  else if (showEditor.value) showEditor.value = false
  else if (detail.value) detail.value = null
}

function onDocumentKeydown(event) {
  if (event.key === 'Escape') closeTopmostDialog()
}

onMounted(() => {
  load()
  document.addEventListener('keydown', onDocumentKeydown)
})

onBeforeUnmount(() => document.removeEventListener('keydown', onDocumentKeydown))
</script>

<template>
  <div class="activity-page">
    <header class="head">
      <div class="title-row">
        <h2><AppIcon name="calendar" :size="20" /> 活动中心</h2>
        <div class="actions">
          <button v-if="isAdmin" class="btn btn-secondary" @click="openSync">
            <AppIcon name="upload-cloud" :size="14" /> 同步公众号
          </button>
          <button v-if="isAdmin" class="btn btn-secondary" :disabled="refining" @click="refinePending">
            <AppIcon name="refresh-cw" :size="14" />
            {{ refining ? 'AI 整理中…' : 'AI 整理待处理' }}
          </button>
          <button v-if="isAdmin" class="btn btn-primary" @click="openEditor(null)">
            <AppIcon name="plus" :size="14" /> 新增活动
          </button>
        </div>
      </div>

      <!-- 管理员看得到草稿数，才能在核对后发布 -->
      <div v-if="isAdmin && stats.total" class="stats">
        <span>共 {{ stats.total }}</span>
        <span>已发布 {{ stats.published }}</span>
        <span>即将开始 {{ stats.upcoming }}</span>
        <span :class="{ warn: stats.drafts > 0 }">待核对草稿 {{ stats.drafts }}</span>
        <span v-for="s in stats.by_source || []" :key="s.source" class="muted">
          {{ sourceLabel(s.source) || s.source }} {{ s.count }}
        </span>
      </div>

      <div class="filters">
        <div class="ac-tabs">
          <button
            v-for="t in WHEN_TABS"
            :key="t.value"
            class="tab"
            :class="{ active: filters.when === t.value }"
            @click="switchWhen(t.value)"
          >
            {{ t.label }}
          </button>
        </div>
        <select v-model="filters.kind" class="ac-input" @change="load()">
          <option value="">全部类型</option>
          <option v-for="k in KINDS" :key="k" :value="k">{{ k }}</option>
        </select>
        <input v-model="filters.q" class="ac-input grow" placeholder="搜索标题或简介" @keyup.enter="load()" />
        <button class="btn btn-secondary" @click="load()">搜索</button>
      </div>
    </header>

    <p v-if="notice" class="notice" @click="notice = ''">{{ notice }}（点击关闭）</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div v-if="loading" class="status">加载中…</div>

    <div v-else-if="!items.length" class="empty">
      <AppIcon name="calendar" :size="34" />
      <p>这里还没有活动</p>
      <p v-if="isAdmin" class="muted small">可以「新增活动」手动录入，或「同步公众号」从公众号文章导入。</p>
    </div>

    <ul v-else class="list">
      <li v-for="item in items" :key="item.id" class="ac-card" @click="openDetail(item)">
        <div class="date">
          <span class="month">{{ monthOf(item.start_at) }}</span>
          <span class="day">{{ dayOf(item.start_at).slice(8) || '—' }}</span>
        </div>
        <div class="body">
          <div class="card-head">
            <h3>{{ item.title }}</h3>
            <span class="ac-badge">{{ item.kind }}</span>
            <span class="ac-badge" :class="`s-${item.status}`">{{ statusLabel(item.status) }}</span>
            <span v-if="isAdmin && item.refine_status" class="ac-badge" :class="`r-${item.refine_status}`">
              {{ REFINE_LABEL[item.refine_status] || item.refine_status }}
            </span>
            <span v-if="isAdmin && unverifiedFields(item).length" class="ac-badge warn-badge">
              ⚠ {{ unverifiedFields(item).join('、') }}待核对
            </span>
          </div>
          <p class="meta">
            <span><AppIcon name="clock" :size="12" /> {{ fmt(item.start_at) }}</span>
            <span v-if="item.location"><AppIcon name="map-pin" :size="12" /> {{ item.location }}</span>
            <span v-if="item.organizer">{{ item.organizer }}</span>
            <span class="when">{{ whenLabel(item) }}</span>
          </p>
          <p v-if="item.summary" class="summary">{{ item.summary }}</p>
        </div>
      </li>
    </ul>

    <!-- 详情 -->
    <div v-if="detail" class="overlay" @click.self="detail = null">
      <div class="dialog" role="dialog" aria-modal="true" :aria-label="detail.title">
        <div class="dialog-head">
          <h3>{{ detail.title }}</h3>
          <button class="icon-btn" type="button" aria-label="关闭" @click="detail = null">
            <AppIcon name="x" :size="16" />
          </button>
        </div>
        <div class="dialog-body">
          <p class="meta-grid">
            <span class="k">类型</span><span>{{ detail.kind }}</span>
            <span class="k">时间</span>
            <span
              >{{ fmt(detail.start_at)
              }}<template v-if="detail.end_at"> ~ {{ fmt(detail.end_at) }}</template></span
            >
            <span class="k">地点</span><span>{{ detail.location || '未填写' }}</span>
            <span class="k">主办</span><span>{{ detail.organizer || '未填写' }}</span>
            <span class="k">来源</span>
            <span>
              {{ sourceLabel(detail.source) || detail.source }}
              <a v-if="detail.source_url" :href="detail.source_url" target="_blank" rel="noreferrer">原文</a>
            </span>
            <span v-if="isAdmin" class="k">状态</span>
            <span v-if="isAdmin">{{ statusLabel(detail.status) }}</span>
          </p>
          <div v-if="isAdmin && detail.refine_status" class="ai-block">
            <div class="ai-head">
              <strong>AI 整理</strong>
              <span class="ac-badge" :class="`r-${detail.refine_status}`">
                {{ REFINE_LABEL[detail.refine_status] || detail.refine_status }}
              </span>
              <span v-if="detail.refine_provider" class="muted">via {{ detail.refine_provider }}</span>
              <button class="btn btn-secondary btn-sm" :disabled="refining" @click="refineOne(detail)">
                <AppIcon name="refresh-cw" :size="12" />
                {{ refining ? '整理中…' : '重新整理' }}
              </button>
            </div>

            <p v-if="unverifiedFields(detail).length" class="warn-box">
              ⚠ 以下字段的原文依据未通过校验：<strong>{{ unverifiedFields(detail).join('、') }}</strong
              >。 这可能是 AI 理解错了，也可能是它编的 —— 活动已自动降级为草稿，请核对原文后再发布。
            </p>

            <table class="ev-table">
              <thead>
                <tr>
                  <th>字段</th>
                  <th>值</th>
                  <th>原文依据</th>
                  <th>置信度</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="f in ['start_at', 'end_at', 'location', 'organizer']" :key="f">
                  <td>{{ FIELD_LABEL[f] }}</td>
                  <td>
                    {{ f === 'start_at' || f === 'end_at' ? fmt(detail[f]) : detail[f] || '—' }}
                  </td>
                  <td class="ev">
                    <span v-if="evidenceOf(detail, f)">{{ evidenceOf(detail, f) }}</span>
                    <span v-else class="muted">未给出</span>
                  </td>
                  <td>
                    <span v-if="confidenceOf(detail, f)" :class="`conf conf-${confidenceOf(detail, f)}`">
                      {{ confidenceLabel(confidenceOf(detail, f)) }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>

            <p v-if="detail.refine_notes" class="ai-notes">整理说明：{{ detail.refine_notes }}</p>
            <p v-if="detail.content_raw" class="muted">
              已保留抓取原文（{{ detail.content_raw.length }} 字符），可随时核对。
            </p>
          </div>

          <p v-if="detail.summary" class="summary-block">{{ detail.summary }}</p>
          <pre v-if="detail.content" class="content">{{ detail.content }}</pre>
          <a
            v-if="detail.registration_url"
            class="btn btn-primary reg"
            :href="detail.registration_url"
            target="_blank"
            rel="noreferrer"
          >
            报名 / 查看详情
          </a>
        </div>
        <div v-if="isAdmin" class="dialog-foot">
          <button v-if="detail.status !== 'published'" class="btn btn-primary" @click="publish(detail)">
            <AppIcon name="check-circle" :size="14" /> 发布
          </button>
          <button class="btn btn-secondary" @click="editFromDetail(detail)">
            <AppIcon name="file-text" :size="14" /> 编辑
          </button>
          <button class="btn btn-danger" @click="remove(detail)">
            <AppIcon name="trash2" :size="14" /> 删除
          </button>
        </div>
      </div>
    </div>

    <!-- 编辑 -->
    <div v-if="showEditor" class="overlay" @click.self="showEditor = false">
      <div class="dialog" role="dialog" aria-modal="true" :aria-label="editing ? '编辑活动' : '新增活动'">
        <div class="dialog-head">
          <h3>{{ editing ? '编辑活动' : '新增活动' }}</h3>
          <button class="icon-btn" type="button" aria-label="关闭" @click="showEditor = false">
            <AppIcon name="x" :size="16" />
          </button>
        </div>
        <div class="dialog-body form">
          <label>标题 *<input v-model="form.title" class="ac-input" /></label>
          <div class="row">
            <label
              >类型
              <select v-model="form.kind" class="ac-input">
                <option v-for="k in KINDS" :key="k" :value="k">{{ k }}</option>
              </select>
            </label>
            <label
              >状态
              <select v-model="form.status" class="ac-input">
                <option value="published">已发布（学生可见）</option>
                <option value="draft">草稿（仅管理员可见）</option>
                <option value="cancelled">已取消</option>
              </select>
            </label>
          </div>
          <div class="row">
            <label>开始时间<input v-model="form.start_at" type="datetime-local" class="ac-input" /></label>
            <label>结束时间<input v-model="form.end_at" type="datetime-local" class="ac-input" /></label>
          </div>
          <div class="row">
            <label>地点<input v-model="form.location" class="ac-input" /></label>
            <label>主办方<input v-model="form.organizer" class="ac-input" /></label>
          </div>
          <label
            >报名链接<input v-model="form.registration_url" class="ac-input" placeholder="https://"
          /></label>
          <label>简介<textarea v-model="form.summary" class="ac-input" rows="2" /></label>
          <label>正文<textarea v-model="form.content" class="ac-input" rows="7" /></label>
          <p v-if="editorError" class="error">{{ editorError }}</p>
        </div>
        <div class="dialog-foot">
          <button class="btn btn-primary" :disabled="saving" @click="save">
            {{ saving ? '保存中…' : '保存' }}
          </button>
          <button class="btn btn-secondary" @click="showEditor = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 同步 -->
    <div v-if="showSync" class="overlay" @click.self="showSync = false">
      <div class="dialog" role="dialog" aria-modal="true" aria-label="同步公众号活动">
        <div class="dialog-head">
          <h3>同步公众号活动</h3>
          <button class="icon-btn" type="button" aria-label="关闭" @click="showSync = false">
            <AppIcon name="x" :size="16" />
          </button>
        </div>
        <div class="dialog-body form">
          <div class="ac-tabs">
            <button class="tab" :class="{ active: syncMode === 'urls' }" @click="syncMode = 'urls'">
              批量导入链接
            </button>
            <button class="tab" :class="{ active: syncMode === 'api' }" @click="syncMode = 'api'">
              公众号自动同步
            </button>
          </div>

          <template v-if="syncMode === 'urls'">
            <p class="hint">每行一个公众号文章链接。<strong>不需要任何凭据</strong>，是最常用的方式。</p>
            <textarea
              v-model="urlText"
              class="ac-input mono"
              rows="7"
              placeholder="https://mp.weixin.qq.com/s/...&#10;https://mp.weixin.qq.com/s/..."
            />
            <p class="hint muted">
              导入的活动会先进入<strong>草稿</strong> —— 正文里的时间地点是自动识别的，可能识别错，
              核对后再发布。已导入过的链接会自动跳过。
            </p>
            <button class="btn btn-primary" :disabled="syncing" @click="runImport">
              {{ syncing ? '导入中…' : '开始导入' }}
            </button>
          </template>

          <template v-else>
            <p v-if="wechatStatus && !wechatStatus.configured" class="warn-box">
              {{ wechatStatus.hint }}
            </p>
            <p v-else-if="wechatStatus" class="hint">
              已配置微信公众号 API（provider: {{ wechatStatus.provider }}）。
            </p>
            <label>公众号账号（可选）<input v-model="syncForm.account" class="ac-input" /></label>
            <label
              >最多拉取条数<input
                v-model.number="syncForm.limit"
                type="number"
                min="1"
                max="50"
                class="ac-input"
            /></label>
            <button
              class="btn btn-primary"
              :disabled="syncing || (wechatStatus && !wechatStatus.configured)"
              @click="runWechatSync"
            >
              {{ syncing ? '同步中…' : '开始同步' }}
            </button>
          </template>

          <p v-if="syncError" class="error">{{ syncError }}</p>

          <div v-if="syncResult" class="result">
            <p>
              成功 {{ syncResult.imported.length }} · 跳过 {{ syncResult.skipped.length }} · 失败
              {{ syncResult.failed.length }}
            </p>
            <ul v-if="syncResult.imported.length">
              <li v-for="r in syncResult.imported" :key="r.id">
                {{ r.title }}
                <span v-if="r.needs_review && r.needs_review.length" class="warn">
                  （待补：{{ r.needs_review.join('、') }}）
                </span>
              </li>
            </ul>
            <ul v-if="syncResult.failed.length" class="failed">
              <li v-for="(r, i) in syncResult.failed" :key="i">{{ r.url }} —— {{ r.reason }}</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.head {
  margin-bottom: var(--space-4);
}
.title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.title-row h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 18px;
}
/* `.actions` 的定义只在 style.css 一处 */
.stats {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: 8px;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.stats .warn {
  color: var(--color-warning);
  font-weight: 600;
}
.filters {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
  flex-wrap: wrap;
}
/* 本页的页签是一排描边按钮（`.tab` 负责按钮本身），容器只要一条横向 flex，
   与共享的下划线页签 `.tabs` 不是同一种形状，所以另起页面内的名字。 */
.ac-tabs {
  display: flex;
  gap: 4px;
}
.tab {
  padding: 5px 12px;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  border-radius: var(--radius-sm);
  cursor: pointer;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.tab.active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: #fff;
}
/* 本页的表单控件比 style.css 的 `.form-input` 小一号（挤在筛选行与两列表单里），
   是刻意不同的变体 —— 所以用页面自己的类名，不占用共享选择器 `.input`。 */
.ac-input {
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  font-size: var(--text-sm);
  background: var(--color-surface);
  color: var(--color-text);
}
.ac-input.grow {
  flex: 1;
  min-width: 160px;
}
.mono {
  font-family: ui-monospace, monospace;
}
.list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
/* 活动条目是可点击的横向列表行（日期 + 正文），不是共享 `.card` 那种竖向内容块，
   形状与内边距都不同，因此自带一套，不借用共享选择器。 */
.ac-card {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: border-color 0.15s;
}
.ac-card:hover {
  border-color: var(--color-primary);
}
.date {
  flex-shrink: 0;
  width: 54px;
  text-align: center;
  border-right: 1px solid var(--color-border-light);
  padding-right: var(--space-3);
}
.date .month {
  display: block;
  font-size: 11px;
  color: var(--color-text-muted);
}
.date .day {
  display: block;
  font-size: 20px;
  font-weight: 600;
  color: var(--color-primary);
}
.body {
  flex: 1;
  min-width: 0;
}
.card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.card-head h3 {
  margin: 0;
  font-size: 15px;
}
/* 活动状态与 AI 整理状态的小胶囊。共享的 `.badge` 是语义色实心圆角片（style.css），
   这一处要的是「灰底 + 描边 + 按状态换描边色」，形状不同，所以另起一个页面内名字，
   不再重定义共享选择器。`display` / `align-items` / `font-weight` 是从共享那条继承过来的，
   改名后不会再拿到，所以要自己补齐，保持原有外观。 */
.ac-badge {
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  font-weight: 500;
  padding: 1px 7px;
  border-radius: 9px;
  background: var(--color-bg);
  color: var(--color-text-secondary);
  border: 1px solid var(--color-border-light);
}
.ac-badge.s-draft {
  color: var(--color-warning);
  border-color: var(--color-warning);
}
.ac-badge.s-cancelled {
  color: var(--color-error);
  border-color: var(--color-error);
}
.ac-badge.r-pending {
  color: var(--color-text-muted);
}
.ac-badge.r-running {
  color: var(--color-primary);
  border-color: var(--color-primary);
}
.ac-badge.r-done {
  color: var(--color-success);
  border-color: var(--color-success);
}
.ac-badge.r-failed,
.ac-badge.warn-badge {
  color: var(--color-warning);
  border-color: var(--color-warning);
}
.ai-block {
  border: 1px solid var(--color-border-light);
  border-radius: var(--radius-sm);
  padding: var(--space-3);
  margin-bottom: var(--space-3);
}
.ai-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: var(--text-sm);
}
/* 颜色交给共享的 `.muted`，这里只补一条更小的字号 */
.ai-head .muted {
  font-size: 11.5px;
}
.ev-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.ev-table th,
.ev-table td {
  text-align: left;
  padding: 5px 6px;
  border-bottom: 1px solid var(--color-border-light);
  vertical-align: top;
}
.ev-table th {
  color: var(--color-text-muted);
  font-weight: 600;
}
.ev-table .ev {
  color: var(--color-text-secondary);
}
.conf {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 8px;
  border: 1px solid var(--color-border);
}
.conf-high {
  color: var(--color-success);
  border-color: var(--color-success);
}
.conf-medium {
  color: var(--color-warning);
  border-color: var(--color-warning);
}
.conf-low {
  color: var(--color-error);
  border-color: var(--color-error);
}
.ai-notes {
  font-size: 12px;
  color: var(--color-text-secondary);
  margin: var(--space-2) 0 4px;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--color-text-secondary);
}
.meta span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.meta .when {
  color: var(--color-primary);
}
.summary {
  margin: 6px 0 0;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-4);
  z-index: 50;
}
.dialog {
  background: var(--color-surface);
  border-radius: var(--radius-lg);
  width: min(680px, 100%);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
}
.dialog-head,
.dialog-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
}
.dialog-head {
  border-bottom: 1px solid var(--color-border-light);
}
.dialog-head h3 {
  margin: 0;
  font-size: 15px;
}
.dialog-foot {
  border-top: 1px solid var(--color-border-light);
  justify-content: flex-end;
}
.dialog-body {
  padding: var(--space-4);
  overflow-y: auto;
}
.icon-btn {
  background: none;
  border: none;
  cursor: pointer;
  color: var(--color-text-muted);
  display: inline-flex;
}
.meta-grid {
  display: grid;
  grid-template-columns: 64px 1fr;
  gap: 6px var(--space-3);
  font-size: var(--text-sm);
  margin: 0 0 var(--space-3);
}
.meta-grid .k {
  color: var(--color-text-muted);
}
.summary-block {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.content {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.7;
  background: var(--color-bg);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  max-height: 300px;
  overflow-y: auto;
}
.reg {
  display: inline-block;
  margin-top: var(--space-3);
  text-decoration: none;
}
.form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.form .row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}
.hint {
  font-size: 12.5px;
  color: var(--color-text-secondary);
  margin: 0;
}
.hint.muted,
.status {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}
.warn-box {
  background: var(--color-warning-bg);
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  line-height: 1.6;
}
.notice {
  background: var(--color-success-bg);
  color: var(--color-success);
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  cursor: pointer;
}
.error {
  color: var(--color-error);
  font-size: 12.5px;
}
.empty {
  text-align: center;
  padding: var(--space-6) 0;
  color: var(--color-text-muted);
}
.empty p {
  margin: 6px 0 0;
}
.result {
  border-top: 1px solid var(--color-border-light);
  padding-top: var(--space-3);
  font-size: var(--text-sm);
}
.result ul {
  margin: 6px 0 0;
  padding-left: 18px;
}
.result .warn {
  color: var(--color-warning);
}
.result .failed {
  color: var(--color-error);
}
@media (max-width: 767px) {
  .form .row {
    grid-template-columns: 1fr;
  }
  .date {
    display: none;
  }
}
</style>
