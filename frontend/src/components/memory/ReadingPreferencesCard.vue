<script setup>
/**
 * 阅读偏好编辑卡：分类多选 + 作者/体裁/语言标签 + 备注。
 *
 * 只编辑显式偏好；借阅派生的分类仍由后端画像与「重新生成」负责。
 */
import { computed, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import TagField from './TagField.vue'

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  categories: { type: Array, default: () => [] },
  saving: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['save'])

const draft = ref({ favorite_categories: [], favorite_authors: [], formats: [], languages: [], notes: '' })

function reset() {
  const source = props.modelValue || {}
  draft.value = {
    favorite_categories: [...(source.favorite_categories || [])],
    favorite_authors: [...(source.favorite_authors || [])],
    formats: [...(source.formats || [])],
    languages: [...(source.languages || [])],
    notes: source.notes || '',
  }
}

watch(() => props.modelValue, reset, { immediate: true, deep: true })

const showAllCategories = ref(false)

const categoryChoices = computed(() => {
  const selected = new Set(draft.value.favorite_categories)
  const top = [...props.categories].sort((a, b) => (b.count || 0) - (a.count || 0))
  const result = []
  for (const item of top) {
    if (result.length >= 30) break
    result.push(item)
  }
  for (const name of selected) {
    if (!result.some((item) => item.category === name)) result.push({ category: name, count: 0 })
  }
  return result
})

/** 未展开时只显示前 12 个分类，已选中的分类始终保留。 */
const visibleCategoryChoices = computed(() => {
  if (showAllCategories.value) return categoryChoices.value
  const selected = new Set(draft.value.favorite_categories)
  const result = []
  for (const item of categoryChoices.value) {
    if (result.length < 12 || selected.has(item.category)) result.push(item)
  }
  return result
})

const isDirty = computed(() => {
  const source = props.modelValue || {}
  return JSON.stringify(normalize(draft.value)) !== JSON.stringify(normalize(source))
})

function normalize(value) {
  return {
    favorite_categories: [...(value.favorite_categories || [])].sort(),
    favorite_authors: [...(value.favorite_authors || [])].sort(),
    formats: [...(value.formats || [])].sort(),
    languages: [...(value.languages || [])].sort(),
    notes: value.notes || '',
  }
}

function toggleCategory(name) {
  const list = draft.value.favorite_categories
  draft.value.favorite_categories = list.includes(name)
    ? list.filter((item) => item !== name)
    : [...list, name]
}

function save() {
  if (props.saving || !isDirty.value) return
  emit('save', normalize(draft.value))
}
</script>

<template>
  <section class="memory-card preference-card">
    <header class="card-head">
      <div class="card-title">
        <span class="card-icon">
          <AppIcon name="book-open" :size="16" />
        </span>
        <h3>手动偏好</h3>
      </div>
      <span v-if="isDirty" class="dirty-dot" title="有未保存的修改">未保存</span>
    </header>

    <div class="pref-block">
      <p class="pref-label">常用分类</p>
      <p v-if="!categoryChoices.length" class="muted small">暂无可选分类</p>
      <div v-else class="category-choices">
        <button
          v-for="item in visibleCategoryChoices"
          :key="item.category"
          type="button"
          class="category-choice"
          :class="{ active: draft.favorite_categories.includes(item.category) }"
          :aria-pressed="draft.favorite_categories.includes(item.category)"
          @click="toggleCategory(item.category)"
        >
          {{ item.category }}
        </button>
      </div>
      <button
        v-if="categoryChoices.length > 12"
        class="more-categories"
        type="button"
        :aria-expanded="showAllCategories"
        @click="showAllCategories = !showAllCategories"
      >
        {{ showAllCategories ? '收起分类' : `更多分类（${categoryChoices.length}）` }}
      </button>
    </div>

    <div class="pref-block">
      <p class="pref-label">偏好作者</p>
      <TagField v-model="draft.favorite_authors" aria-label="偏好作者" placeholder="如：刘慈欣、汪曾祺" />
    </div>

    <div class="pref-block">
      <p class="pref-label">体裁 / 载体</p>
      <TagField
        v-model="draft.formats"
        aria-label="体裁或载体"
        placeholder="如：纸质、电子、有声"
        :suggestions="['纸质', '电子', '有声', '期刊']"
      />
    </div>

    <div class="pref-block">
      <p class="pref-label">语言</p>
      <TagField
        v-model="draft.languages"
        aria-label="阅读语言"
        placeholder="如：中文、英文"
        :suggestions="['中文', '英文', '日文', '其他']"
      />
    </div>

    <div class="pref-block">
      <label class="pref-label" for="reading-notes">备注</label>
      <textarea
        id="reading-notes"
        v-model="draft.notes"
        class="form-textarea"
        rows="3"
        maxlength="1000"
        placeholder="例如：希望少推荐过于专业的理论书"
      ></textarea>
    </div>

    <p v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
    </p>

    <button
      class="btn btn-secondary btn-sm save-btn"
      type="button"
      :disabled="saving || !isDirty"
      @click="save"
    >
      {{ saving ? '保存中…' : '保存阅读偏好' }}
    </button>
  </section>
</template>

<style scoped>
.preference-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-3);
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.card-title h3 {
  margin: 0;
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
}

.card-icon {
  display: inline-flex;
  color: var(--color-text-muted);
}

.dirty-dot {
  color: var(--color-warning-text);
  font-size: var(--text-xs);
}

.pref-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.pref-label {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
}

.category-choices {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  max-height: 150px;
  overflow-y: auto;
}

.more-categories {
  align-self: flex-start;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary-text);
  font-size: var(--text-xs);
  cursor: pointer;
}

.more-categories:hover {
  text-decoration: underline;
}

.category-choice {
  padding: 3px 9px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
}

.category-choice:hover {
  border-color: var(--color-primary);
}

.category-choice.active {
  border-color: transparent;
  background: var(--color-nav-active);
  /* 浅蓝药丸上的文字用墨色：与 .nav-item.active（侧栏激活项）、
     .session-row.active（会话选中）同一套选中语言 —— 规范里激活态
     统一是「墨字 + 浅蓝药丸」，亮蓝留给主行动点。
     顺带修掉 --color-primary-text 压在药丸上只有 4.4:1 的问题。 */
  color: var(--color-nav-text);
}

.save-btn {
  align-self: flex-start;
}
</style>
