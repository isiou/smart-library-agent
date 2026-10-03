<script setup>
import { ref, onMounted, watch } from 'vue'
import { useAuthStore } from '../../stores/auth'
import * as memoryApi from '../../api/memory'
import AppIcon from '../common/AppIcon.vue'

const emit = defineEmits(['close'])
const authStore = useAuthStore()

const profile = ref(null)
const loading = ref(true)
const error = ref('')
const resetting = ref(false)

async function loadProfile() {
  if (!authStore.isAuthenticated) {
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  try {
    profile.value = await memoryApi.getProfile()
  } catch (e) {
    error.value = '加载失败'
  } finally {
    loading.value = false
  }
}

async function handleReset() {
  if (!confirm('确定要清除所有长期记忆吗？此操作不可撤销。')) return
  resetting.value = true
  try {
    await memoryApi.resetMemory()
    await loadProfile()
  } catch {
    error.value = '重置失败'
  } finally {
    resetting.value = false
  }
}

const categoryNames = {
  fiction: '小说',
  literature: '文学',
  science: '科学',
  technology: '技术',
  history: '历史',
  philosophy: '哲学',
  art: '艺术',
}

// Reload whenever the identity changes. Mount-only loading left the panel
// empty after login and, worse, still showing the previous user's name,
// department, preference tags and borrowing history after logout.
watch(
  () => authStore.isAuthenticated,
  (isAuthed) => {
    if (isAuthed) {
      loadProfile()
    } else {
      profile.value = null
      error.value = ''
      loading.value = false
    }
  },
)

onMounted(loadProfile)
</script>

<template>
  <div class="memory-panel">
    <div class="panel-header">
      <h3>长期记忆</h3>
      <button class="btn btn-ghost" @click="emit('close')">
        <AppIcon name="x" :size="16" />
      </button>
    </div>

    <div v-if="loading" class="panel-body">
      <div class="status-msg">加载中...</div>
    </div>
    <div v-else-if="error" class="panel-body">
      <div class="status-msg error">{{ error }}</div>
      <button class="btn btn-secondary" @click="loadProfile">重试</button>
    </div>
    <div v-else-if="profile" class="panel-body">
      <!-- User Info -->
      <section class="mem-section">
        <h4>用户画像</h4>
        <div class="mem-row">
          <span class="label">姓名</span><span>{{ profile.full_name }}</span>
        </div>
        <div class="mem-row" v-if="profile.department">
          <span class="label">院系</span><span>{{ profile.department }}</span>
        </div>
        <div class="mem-row" v-if="profile.major">
          <span class="label">专业</span><span>{{ profile.major }}</span>
        </div>
        <div class="mem-row" v-if="profile.grade">
          <span class="label">年级</span><span>{{ profile.grade }}</span>
        </div>
      </section>

      <!-- Preference Tags -->
      <section class="mem-section">
        <h4>偏好标签</h4>
        <div v-if="profile.tags && profile.tags.length > 0" class="tag-list">
          <span
            v-for="t in profile.tags"
            :key="t.tag"
            class="tag-chip"
            :title="'权重: ' + t.weight + ' | 来源: ' + t.source"
          >
            {{ t.tag }}
            <span class="tag-weight">{{ t.weight }}</span>
          </span>
        </div>
        <div v-else class="empty-hint">暂无偏好标签</div>
      </section>

      <!-- Borrowing -->
      <section class="mem-section">
        <h4>借阅偏好</h4>
        <div v-if="profile.borrowing_categories && profile.borrowing_categories.length > 0" class="tag-list">
          <span v-for="cat in profile.borrowing_categories" :key="cat" class="tag-chip tag-category">
            {{ categoryNames[cat] || cat }}
          </span>
        </div>
        <div v-else class="empty-hint">暂无借阅记录</div>
      </section>

      <!-- Recent Recommendations -->
      <section class="mem-section">
        <h4>推荐历史</h4>
        <div v-if="profile.recent_recommendations && profile.recent_recommendations.length > 0">
          <div v-for="(rec, i) in profile.recent_recommendations.slice(0, 5)" :key="i" class="rec-item">
            <div class="rec-query">"{{ rec.query }}"</div>
            <div class="rec-books">
              <span
                v-for="b in rec.books"
                :key="b.book_id"
                class="rec-book"
                :class="{ accepted: b.accepted }"
              >
                {{ b.title }}{{ b.accepted ? ' ✓' : '' }}
              </span>
            </div>
          </div>
        </div>
        <div v-else class="empty-hint">暂无推荐记录</div>
      </section>
    </div>

    <div class="panel-footer">
      <button class="btn btn-danger btn-reset" :disabled="resetting" @click="handleReset">
        {{ resetting ? '重置中...' : '重置全部记忆' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.memory-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--color-surface);
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.panel-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
}

.panel-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4);
}

.panel-footer {
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--color-border);
  flex-shrink: 0;
}

.mem-section {
  margin-bottom: var(--space-4);
}

.mem-section h4 {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--color-text-muted);
  text-transform: uppercase;
  margin-bottom: var(--space-2);
  padding-bottom: var(--space-1);
  border-bottom: 1px solid var(--color-border-light);
}

.mem-row {
  display: flex;
  justify-content: space-between;
  padding: 4px 0;
  font-size: var(--text-sm);
}

.mem-row .label {
  color: var(--color-text-muted);
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 10px;
  border-radius: var(--radius-full);
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-size: var(--text-xs);
  font-weight: 500;
}

.tag-weight {
  font-size: 10px;
  opacity: 0.6;
}

.tag-category {
  background: var(--color-surface-hover);
  color: var(--color-text-secondary);
}

.empty-hint {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  font-style: italic;
}

.rec-item {
  margin-bottom: var(--space-2);
}

.rec-query {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-bottom: 2px;
}

.rec-books {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.rec-book {
  font-size: var(--text-xs);
  padding: 1px 8px;
  border-radius: var(--radius-sm);
  background: var(--color-surface-hover);
}

.rec-book.accepted {
  color: var(--color-success);
}

.btn-reset {
  width: 100%;
  font-size: var(--text-sm);
}

.btn-danger {
  background: var(--color-error-bg);
  color: var(--color-error);
  border: 1px solid var(--color-error);
}

.btn-danger:hover {
  background: var(--color-error);
  color: white;
}
</style>
