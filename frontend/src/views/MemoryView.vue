<script setup>
/** 长期记忆管理页 */
import { computed, onMounted, ref, watch } from 'vue'
import { extractErrorMessage } from '../api/client'
import * as memoryApi from '../api/memory'
import { listCategories } from '../api/books'
import ConfirmDialog from '../components/common/ConfirmDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import MemoryItemDialog from '../components/memory/MemoryItemDialog.vue'
import ReadingPreferencesCard from '../components/memory/ReadingPreferencesCard.vue'
import { notify } from '../composables/useNotice'
import { useAsyncGuard } from '../composables/useAsyncGuard'
import { useAuthStore } from '../stores/auth'
import { categoryLabel, sourceLabel } from '../utils/displayLabels'
import { formatDate } from '../utils/format'
import { MEMORY_KINDS, memoryKindLabel } from '../utils/memoryMeta'

const auth = useAuthStore()
const profile = ref(null)
const items = ref([])
const preferences = ref({
  favorite_categories: [],
  favorite_authors: [],
  formats: [],
  languages: [],
  notes: '',
})
const categories = ref([])
const { loading, error, run } = useAsyncGuard('无法读取长期记忆')
const busy = ref(false)
const rebuilding = ref(false)

const MEMORY_TABS = [
  { key: 'items', label: '我的记忆' },
  { key: 'preferences', label: '阅读偏好' },
  { key: 'profile', label: '推荐与画像' },
]
const activeTab = ref('items')

const itemFilter = ref('all')
const showItemDialog = ref(false)
const editingItem = ref(null)
const itemSaving = ref(false)
const itemError = ref('')
const showDeleteItemConfirm = ref(false)
const deletingItem = ref(null)
const itemBusyId = ref(null)
const expandedItems = ref(new Set())

const prefSaving = ref(false)
const prefError = ref('')

const showResetConfirm = ref(false)
const showClearRecommendationsConfirm = ref(false)
const visibility = ref({ profile_visibility: 'peers', show_affiliation: false })
const visibilityOriginal = ref({ profile_visibility: 'peers', show_affiliation: false })
const visibilitySaving = ref(false)
const visibilityError = ref('')

const tags = computed(() =>
  [...(profile.value?.tags || [])].sort((a, b) => (b.weight || 0) - (a.weight || 0)),
)

const borrowingCategories = computed(() => (profile.value?.borrowing_categories || []).filter(Boolean))
const canRebuild = computed(() => borrowingCategories.value.length > 0)
const hasMemory = computed(
  () => tags.value.length > 0 || items.value.length > 0 || (profile.value?.memory_count || 0) > 0,
)

const identity = computed(() => {
  const p = profile.value
  if (!p) return []
  return [
    ['院系', p.department],
    ['专业', p.major],
    ['年级', p.grade],
  ].filter(([, value]) => value)
})

const initial = computed(() => {
  const name = String(profile.value?.full_name || profile.value?.username || '').trim()
  return name ? Array.from(name)[0].toUpperCase() : '·'
})

const filterOptions = computed(() => [
  { value: 'all', label: '全部' },
  ...MEMORY_KINDS.map((kind) => ({ value: kind.value, label: kind.label })),
  { value: 'inactive', label: '已停用' },
])

const filteredItems = computed(() => {
  if (itemFilter.value === 'all') return items.value
  if (itemFilter.value === 'inactive') return items.value.filter((item) => !item.active)
  return items.value.filter((item) => item.kind === itemFilter.value)
})

const visibilityDirty = computed(
  () => JSON.stringify(visibility.value) !== JSON.stringify(visibilityOriginal.value),
)

/** 切换Expanded信息 */
function toggleExpanded(itemId) {
  const next = new Set(expandedItems.value)
  if (next.has(itemId)) next.delete(itemId)
  else next.add(itemId)
  expandedItems.value = next
}

const recommendations = computed(() => {
  const seen = new Set()
  const result = []
  for (const record of profile.value?.recent_recommendations || []) {
    const books = Array.isArray(record.books) ? record.books : []
    const titles = books.map((book) => (typeof book === 'string' ? book : book?.title)).filter(Boolean)
    if (!titles.length && (record.book_title || record.title)) {
      titles.push(record.book_title || record.title)
    }
    for (const rawTitle of titles) {
      const title = String(rawTitle).trim()
      if (!title || seen.has(title)) continue
      seen.add(title)
      result.push({
        id: `${record.created_at || ''}-${title}`,
        title,
        created_at: record.created_at,
        accepted: record.accepted,
      })
      if (result.length >= 10) return result
    }
  }
  return result
})

const preferenceCount = computed(() => {
  const value = preferences.value || {}
  return (
    (value.favorite_categories?.length || 0) +
    (value.favorite_authors?.length || 0) +
    (value.formats?.length || 0) +
    (value.languages?.length || 0)
  )
})

/** 标签页统计信息 */
function tabCount(key) {
  if (key === 'items') return items.value.length
  if (key === 'preferences') return preferenceCount.value
  return recommendations.value.length
}

/** currentOwner信息 */
function currentOwner() {
  return auth.user?.id || auth.user?.username || ''
}

/**
 * 加载信息
 */
async function load() {
  const owner = currentOwner()
  const data = await run(
    async () => {
      const [profileData, itemData, prefData, categoryData] = await Promise.all([
        memoryApi.getProfile(),
        memoryApi.listMemoryItems(),
        memoryApi.getReadingPreferences(),
        listCategories().catch(() => []),
      ])
      return { profileData, itemData, prefData, categoryData }
    },
    { latest: true, latestKey: 'memory' },
  )
  if (!data || owner !== currentOwner()) return
  profile.value = data.profileData
  items.value = data.itemData || []
  preferences.value = data.prefData || {}
  categories.value = data.categoryData || []
  visibility.value = {
    profile_visibility: data.profileData.visibility?.profile_visibility || 'peers',
    show_affiliation: Boolean(data.profileData.visibility?.show_affiliation),
  }
  visibilityOriginal.value = { ...visibility.value }
}

/** 打开创建信息 */
function openCreate() {
  editingItem.value = null
  itemError.value = ''
  showItemDialog.value = true
}

/** 打开Edit信息 */
function openEdit(item) {
  editingItem.value = item
  itemError.value = ''
  showItemDialog.value = true
}

/**
 * 保存条目信息
 *
 * @param payload 参数值
 */
async function saveItem(payload) {
  if (itemSaving.value) return
  itemSaving.value = true
  itemError.value = ''
  try {
    if (editingItem.value) {
      await memoryApi.updateMemoryItem(editingItem.value.id, payload)
    } else {
      await memoryApi.createMemoryItem(payload)
    }
    showItemDialog.value = false
    notify(editingItem.value ? '记忆已更新' : '记忆已添加')
    await load()
  } catch (e) {
    itemError.value = extractErrorMessage(e, '保存记忆失败')
  } finally {
    itemSaving.value = false
  }
}

/** ask删除信息 */
function askDelete(item) {
  deletingItem.value = item
  showDeleteItemConfirm.value = true
}

/**
 * 确认删除条目信息
 */
async function confirmDeleteItem() {
  if (!deletingItem.value) return
  const target = deletingItem.value
  showDeleteItemConfirm.value = false
  itemBusyId.value = target.id
  try {
    await memoryApi.deleteMemoryItem(target.id)
    deletingItem.value = null
    notify('记忆已删除')
    await load()
  } catch (e) {
    notify(extractErrorMessage(e, '删除记忆失败'), 'error')
  } finally {
    itemBusyId.value = null
  }
}

/** 切换条目信息 */
async function toggleItem(item, field) {
  itemBusyId.value = item.id
  try {
    await memoryApi.updateMemoryItem(item.id, { [field]: !item[field] })
    items.value = items.value.map((row) => (row.id === item.id ? { ...row, [field]: !item[field] } : row))
  } catch (e) {
    notify(extractErrorMessage(e, '更新记忆失败'), 'error')
  } finally {
    itemBusyId.value = null
  }
}

/**
 * 保存Preferences信息
 *
 * @param draft 参数值
 */
async function savePreferences(draft) {
  prefSaving.value = true
  prefError.value = ''
  try {
    preferences.value = await memoryApi.updateReadingPreferences(draft)
    notify('阅读偏好已保存')
  } catch (e) {
    prefError.value = extractErrorMessage(e, '保存阅读偏好失败')
  } finally {
    prefSaving.value = false
  }
}

/**
 * 保存Visibility信息
 */
async function saveVisibility() {
  if (!visibilityDirty.value) return
  visibilitySaving.value = true
  visibilityError.value = ''
  try {
    const data = await memoryApi.updateProfileVisibility(visibility.value)
    visibility.value = { ...data }
    visibilityOriginal.value = { ...data }
    notify('资料可见性已更新')
  } catch (e) {
    visibilityError.value = extractErrorMessage(e, '保存可见性失败')
  } finally {
    visibilitySaving.value = false
  }
}

/**
 * rebuild信息
 */
async function rebuild() {
  rebuilding.value = true
  try {
    const result = await memoryApi.rebuildMemory()
    const count = result.tags?.length || 0
    const skipped = result.skipped?.length || 0
    notify(
      result.borrowings
        ? `已按 ${result.borrowings} 条借阅记录重建：写入 ${count} 个标签${
            skipped ? `，跳过 ${skipped} 个已由其它来源记录的标签` : ''
          }。`
        : '该账号暂无借阅记录，暂无可派生的偏好标签',
      result.borrowings ? 'success' : 'info',
    )
    await load()
  } catch (e) {
    notify(extractErrorMessage(e, '重建失败'), 'error')
  } finally {
    rebuilding.value = false
  }
}

/**
 * 确认清空Recommendations信息
 */
async function confirmClearRecommendations() {
  showClearRecommendationsConfirm.value = false
  busy.value = true
  try {
    const result = await memoryApi.clearRecommendations()
    const deleted = Number(result?.deleted || 0)
    notify(
      deleted ? `已清除 ${deleted} 条推荐记录。` : '没有可清除的推荐记录。',
      deleted ? 'success' : 'info',
    )
    await load()
  } catch (e) {
    notify(extractErrorMessage(e, '清除推荐记录失败'), 'error')
  } finally {
    busy.value = false
  }
}

/**
 * 确认重置信息
 */
async function confirmReset() {
  showResetConfirm.value = false
  busy.value = true
  try {
    await memoryApi.resetMemory()
    notify('长期记忆已全部清空，之后会重新开始积累。')
    await load()
  } catch (e) {
    notify(extractErrorMessage(e, '清空失败'), 'error')
  } finally {
    busy.value = false
  }
}

watch(
  () => auth.user?.id || auth.user?.username || '',
  () => {
    profile.value = null
    items.value = []
    preferences.value = {
      favorite_categories: [],
      favorite_authors: [],
      formats: [],
      languages: [],
      notes: '',
    }
    activeTab.value = 'items'
    rebuilding.value = false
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
    <header class="page-head memory-head">
      <div class="head-copy">
        <p class="eyebrow">个人数据</p>
        <h1>长期记忆</h1>
        <p class="page-subtitle">管理助手记住的内容、阅读偏好与推荐反馈</p>
      </div>
      <div class="head-actions">
        <button class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="15" />
          新建记忆
        </button>
      </div>
    </header>

    <div v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
      <button class="btn btn-secondary btn-sm" type="button" @click="load">重试</button>
    </div>

    <div v-if="loading && !profile" class="loading-state" role="status">
      <AppIcon name="loader" :size="18" />
      <span>加载中…</span>
    </div>

    <template v-else-if="profile">
      <nav class="memory-tabs segmented" aria-label="长期记忆分区">
        <button
          v-for="tab in MEMORY_TABS"
          :key="tab.key"
          type="button"
          :class="{ active: activeTab === tab.key }"
          :aria-pressed="activeTab === tab.key"
          @click="activeTab = tab.key"
        >
          {{ tab.label }}
          <span v-if="tabCount(tab.key)" class="tab-count">{{ tabCount(tab.key) }}</span>
        </button>
      </nav>

      <section v-show="activeTab === 'items'" class="memory-panel">
        <header class="panel-head">
          <div>
            <h2>我的记忆</h2>
            <p>助手会在对话中优先使用置顶与启用中的记忆。</p>
          </div>
        </header>

        <div class="segmented memory-filters" role="group" aria-label="记忆筛选">
          <button
            v-for="option in filterOptions"
            :key="option.value"
            type="button"
            :class="{ active: itemFilter === option.value }"
            :aria-pressed="itemFilter === option.value"
            @click="itemFilter = option.value"
          >
            {{ option.label }}
          </button>
        </div>

        <div v-if="!filteredItems.length" class="empty-state">
          <AppIcon name="target" :size="34" />
          <p>{{ itemFilter === 'all' ? '还没有自定义记忆' : '没有符合筛选条件的记忆' }}</p>
          <button
            v-if="itemFilter === 'all'"
            class="btn btn-secondary btn-sm"
            type="button"
            @click="openCreate"
          >
            新建第一条记忆
          </button>
        </div>
        <div v-else class="memory-list">
          <article
            v-for="item in filteredItems"
            :key="item.id"
            class="memory-item"
            :class="{ inactive: !item.active }"
          >
            <header class="memory-item-head">
              <span class="kind-badge" :data-kind="item.kind">{{ memoryKindLabel(item.kind) }}</span>
              <strong class="memory-item-title" :title="item.title">{{ item.title }}</strong>
              <AppIcon v-if="item.pinned" name="pin" :size="12" class="item-pin" />
              <div class="item-actions">
                <button
                  class="item-action"
                  type="button"
                  :title="item.pinned ? '取消置顶' : '置顶'"
                  :aria-label="item.pinned ? '取消置顶' : '置顶'"
                  :disabled="itemBusyId === item.id"
                  @click="toggleItem(item, 'pinned')"
                >
                  <AppIcon name="pin" :size="13" />
                </button>
                <button
                  class="item-action"
                  type="button"
                  title="编辑"
                  aria-label="编辑记忆"
                  :disabled="itemBusyId === item.id"
                  @click="openEdit(item)"
                >
                  <AppIcon name="pencil" :size="13" />
                </button>
                <button
                  class="item-action danger"
                  type="button"
                  title="删除"
                  aria-label="删除记忆"
                  :disabled="itemBusyId === item.id"
                  @click="askDelete(item)"
                >
                  <AppIcon name="trash2" :size="13" />
                </button>
              </div>
            </header>
            <p v-if="item.content" class="memory-content" :class="{ expanded: expandedItems.has(item.id) }">
              {{ item.content }}
            </p>
            <button
              v-if="item.content && item.content.length > 120"
              class="memory-expand"
              type="button"
              :aria-expanded="expandedItems.has(item.id)"
              @click="toggleExpanded(item.id)"
            >
              {{ expandedItems.has(item.id) ? '收起' : '展开全文' }}
            </button>
            <div class="memory-meta">
              <span v-for="tag in item.tags" :key="tag" class="tag-pill">{{ tag }}</span>
              <label class="active-toggle">
                <input
                  type="checkbox"
                  :checked="item.active"
                  :disabled="itemBusyId === item.id"
                  @change="toggleItem(item, 'active')"
                />
                <span>{{ item.active ? '启用中' : '已停用' }}</span>
              </label>
            </div>
          </article>
        </div>
      </section>

      <section v-show="activeTab === 'preferences'" class="memory-panel">
        <header class="panel-head">
          <div>
            <h2>阅读偏好</h2>
            <p>手动偏好优先于自动积累；两者都会参与荐书。</p>
          </div>
        </header>

        <div class="preference-layout">
          <ReadingPreferencesCard
            :model-value="preferences"
            :categories="categories"
            :saving="prefSaving"
            :error="prefError"
            @save="savePreferences"
          />

          <section class="auto-block" aria-labelledby="auto-tags-title">
            <header class="auto-head">
              <div>
                <h3 id="auto-tags-title">自动积累</h3>
                <p class="muted small">来自对话、推荐反馈与借阅记录，按权重排序。</p>
              </div>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                :disabled="rebuilding || !canRebuild"
                :title="canRebuild ? '' : '暂无借阅记录可派生偏好标签'"
                @click="rebuild"
              >
                <AppIcon name="refresh-cw" :size="13" />
                {{ rebuilding ? '生成中…' : '按借阅记录重新生成' }}
              </button>
            </header>

            <p v-if="!canRebuild" class="form-hint">暂无借阅记录，无法派生新的偏好标签。</p>
            <p v-if="!tags.length" class="auto-empty">暂无偏好标签</p>
            <ul v-else class="auto-tag-list">
              <li v-for="tag in tags" :key="tag.tag" class="auto-tag-row">
                <span class="auto-tag-name" :title="tag.tag">{{ tag.tag }}</span>
                <span class="auto-tag-source">{{ sourceLabel(tag.source) }}</span>
                <span class="auto-tag-weight" :title="`权重 ${tag.weight}`">{{ tag.weight }}</span>
              </li>
            </ul>
          </section>
        </div>
      </section>

      <template v-if="activeTab === 'profile'">
        <div class="profile-layout">
          <section class="memory-panel">
            <header class="panel-head">
              <div>
                <h2>推荐记录</h2>
                <p>助手最近推荐过的书目。</p>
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

            <div v-if="!recommendations.length" class="empty-state compact">
              <AppIcon name="book-open" :size="32" />
              <p>暂无推荐记录</p>
            </div>
            <ul v-else class="rec-list">
              <li v-for="(item, index) in recommendations" :key="item.id || index">
                <span class="rec-icon">
                  <AppIcon name="book-open" :size="14" />
                </span>
                <span class="rec-title" :title="item.title">{{ item.title }}</span>
                <span v-if="item.created_at" class="rec-date">{{ formatDate(item.created_at) }}</span>
              </li>
            </ul>
          </section>

          <section class="memory-panel">
            <header class="panel-head">
              <div>
                <h2>阅读画像</h2>
                <p>院系、借阅分类与资料可见范围。</p>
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

            <div v-if="borrowingCategories.length" class="fact-block">
              <p class="fact-label">借阅分类</p>
              <div class="chips">
                <span v-for="category in borrowingCategories" :key="category" class="category-chip">
                  {{ categoryLabel(category) }}
                </span>
              </div>
            </div>

            <div class="visibility-block">
              <h3 class="visibility-title">资料可见性</h3>
              <label class="visibility-label" for="profile-visibility">谁可以看到你的资料</label>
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
              <p class="form-hint">公开会进入读者列表；仅撮合不会进入列表；院系与专业默认隐藏。</p>
              <p v-if="visibilityError" class="visibility-error" role="alert">{{ visibilityError }}</p>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                :disabled="visibilitySaving || !visibilityDirty"
                @click="saveVisibility"
              >
                {{ visibilitySaving ? '保存中…' : '保存可见性' }}
              </button>
            </div>
          </section>
        </div>

        <section v-if="hasMemory" class="danger-row">
          <div class="danger-copy">
            <h2>清空全部记忆</h2>
            <p>删除全部偏好标签、自定义记忆、阅读偏好与记忆条目，不可撤销。</p>
          </div>
          <button
            class="btn btn-danger btn-sm"
            type="button"
            :disabled="busy"
            @click="showResetConfirm = true"
          >
            清空全部记忆
          </button>
        </section>
      </template>
    </template>

    <MemoryItemDialog
      :show="showItemDialog"
      :item="editingItem"
      :saving="itemSaving"
      :error="itemError"
      @close="showItemDialog = false"
      @save="saveItem"
    />

    <ConfirmDialog
      :show="showDeleteItemConfirm"
      title="删除记忆"
      :message="`确定删除「${deletingItem?.title || ''}」吗？`"
      confirm-label="删除"
      tone="danger"
      @confirm="confirmDeleteItem"
      @cancel="showDeleteItemConfirm = false"
    />

    <ConfirmDialog
      :show="showClearRecommendationsConfirm"
      title="清除推荐记录"
      message="删除全部推荐与推荐反馈记录，偏好标签、自定义记忆、对话历史和借阅记录不受影响"
      tone="danger"
      confirm-label="清除"
      @confirm="confirmClearRecommendations"
      @cancel="showClearRecommendationsConfirm = false"
    />

    <ConfirmDialog
      :show="showResetConfirm"
      title="清空全部记忆"
      message="删除全部偏好标签、自定义记忆、阅读偏好与记忆条目，不可撤销，对话历史不受影响"
      tone="danger"
      confirm-label="清空全部"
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
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.memory-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-actions {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.memory-tabs {
  display: flex;
  width: fit-content;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}

.memory-tabs::-webkit-scrollbar {
  display: none;
}

.memory-tabs button {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  gap: 3px;
}

.tab-count {
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
  font-variant-numeric: tabular-nums;
}

.memory-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--color-border);
}

.panel-head h2 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-md);
  font-weight: var(--weight-medium);
}

.panel-head p {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.memory-filters {
  align-self: flex-start;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}

.memory-filters::-webkit-scrollbar {
  display: none;
}

.memory-list {
  display: flex;
  flex-direction: column;
}

.memory-item {
  padding: var(--space-4) 0;
  border-top: 1px solid var(--color-border);
}

.memory-item:first-child {
  padding-top: 2px;
  border-top: 0;
}

.memory-item:last-child {
  padding-bottom: 0;
}

.memory-item.inactive {
  opacity: 0.62;
}

.memory-item-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.kind-badge {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.kind-badge[data-kind='fact'] {
  background: var(--color-info-bg);
  color: var(--color-info-text);
}

.kind-badge[data-kind='preference'] {
  background: var(--color-success-bg);
  color: var(--color-success-text);
}

.kind-badge[data-kind='goal'] {
  background: var(--color-warning-bg);
  color: var(--color-warning-text);
}

.kind-badge[data-kind='dislike'] {
  background: var(--color-error-bg);
  color: var(--color-error-text);
}

.memory-item-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-pin {
  flex-shrink: 0;
  color: var(--color-primary-text);
}

.item-actions {
  display: flex;
  gap: 2px;
  flex-shrink: 0;
}

.item-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
}

.item-action:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.item-action.danger:hover {
  background: var(--color-error-bg);
  /** 错误底色上的前景用 --color-error-text：亮色下 --color-error 只有 4.4:1， */
  color: var(--color-error-text);
}

.memory-content {
  margin: var(--space-2) 0 0;
  color: var(--color-text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.memory-content.expanded {
  display: block;
  overflow: visible;
  -webkit-line-clamp: unset;
}

.memory-expand {
  margin-top: 2px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
}

.memory-expand:hover {
  text-decoration: underline;
}

.memory-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin-top: var(--space-2);
}

.tag-pill {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.active-toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-left: auto;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.preference-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  gap: var(--space-6);
  align-items: start;
}

.auto-block {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-3);
  padding-left: var(--space-6);
  border-left: 1px solid var(--color-border-light);
}

.auto-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.auto-head h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
}

.auto-head p {
  margin: 0;
}

.auto-head .btn {
  flex-shrink: 0;
}

.auto-empty {
  margin: 0;
  padding: var(--space-4) 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.auto-tag-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}

.auto-tag-row {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  padding: 7px 0;
  border-top: 1px solid var(--color-border-light);
}

.auto-tag-row:first-child {
  padding-top: 0;
  border-top: 0;
}

.auto-tag-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.auto-tag-source {
  flex-shrink: 0;
  color: var(--color-text-muted);
  font-size: var(--text-2xs);
}

.auto-tag-weight {
  min-width: 20px;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.profile-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.rec-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}

.rec-list li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border-top: 1px solid var(--color-border);
}

.rec-list li:first-child {
  border-top: 0;
}

.rec-icon {
  display: inline-flex;
  color: var(--color-text-muted);
}

.rec-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rec-date {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.ghost-action {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
}

.ghost-action:focus-visible {
  outline: 1px solid var(--color-primary);
  outline-offset: 1px;
}

.ghost-action.danger {
  color: var(--color-error-text);
}

.identity {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.identity-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
}

.identity-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.identity-copy span {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.facts {
  display: grid;
  gap: var(--space-1);
  margin: 0;
}

.facts div {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  font-size: var(--text-sm);
}

.facts dt {
  color: var(--color-text-muted);
}

.facts dd {
  margin: 0;
  text-align: right;
}

.fact-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.fact-label {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.category-chip {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.visibility-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}

.visibility-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.visibility-label {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.visibility-check {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}

.visibility-error {
  margin: 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

.danger-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}

.danger-copy h2 {
  margin: 0 0 2px;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.danger-copy p {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.empty-state.compact {
  padding: var(--space-8) var(--space-4);
}

.loading-state {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-6) 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

@media (max-width: 900px) {
  .preference-layout,
  .profile-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .auto-block {
    padding-top: var(--space-4);
    padding-left: 0;
    border-top: 1px solid var(--color-border-light);
    border-left: 0;
  }
}

@media (max-width: 767px) {
  .memory-head {
    align-items: flex-start;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1;
    justify-content: center;
  }

  .memory-panel {
    gap: var(--space-3);
  }

  .memory-tabs button {
    flex: 0 0 auto;
    padding-inline: 10px;
  }

  .memory-item-head {
    flex-wrap: wrap;
  }

  .item-actions {
    margin-left: auto;
  }
}
</style>
