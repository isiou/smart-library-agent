<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { useAuthStore } from '../../stores/auth'
import * as memoryApi from '../../api/memory'
import AppIcon from '../common/AppIcon.vue'

const emit = defineEmits(['close'])
const authStore = useAuthStore()

function handleEsc(e) {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => document.addEventListener('keydown', handleEsc))
onUnmounted(() => document.removeEventListener('keydown', handleEsc))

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
  } catch {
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

onMounted(loadProfile)
</script>

<template>
  <div class="memory-panel">
    <div class="panel-header">
      <div class="panel-header-left">
        <AppIcon name="user" :size="16" />
        <h3>长期记忆</h3>
      </div>
      <button class="btn-close" @click="emit('close')">
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <div v-if="loading" class="panel-body">
      <div class="state-empty">
        <div class="state-spinner"></div>
        <p>加载中...</p>
      </div>
    </div>

    <div v-else-if="error" class="panel-body">
      <div class="state-empty">
        <AppIcon name="alert-circle" :size="28" class="state-icon error" />
        <p>{{ error }}</p>
        <button class="btn btn-ghost" @click="loadProfile">重试</button>
      </div>
    </div>

    <div v-else-if="profile" class="panel-body">
      <section class="mem-section">
        <div class="section-label">用户画像</div>
        <div class="profile-card">
          <div class="profile-avatar">{{ (profile.full_name || '?')[0] }}</div>
          <div class="profile-info">
            <div class="profile-name">{{ profile.full_name }}</div>
            <div v-if="profile.department" class="profile-meta">{{ profile.department }}</div>
            <div v-if="profile.major || profile.grade" class="profile-meta">
              {{ [profile.major, profile.grade].filter(Boolean).join(' · ') }}
            </div>
          </div>
        </div>
      </section>

      <section class="mem-section">
        <div class="section-label">偏好标签</div>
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

      <section class="mem-section">
        <div class="section-label">借阅偏好</div>
        <div v-if="profile.borrowing_categories && profile.borrowing_categories.length > 0" class="tag-list">
          <span v-for="cat in profile.borrowing_categories" :key="cat" class="tag-chip tag-category">
            {{ categoryNames[cat] || cat }}
          </span>
        </div>
        <div v-else class="empty-hint">暂无借阅记录</div>
      </section>

      <section class="mem-section">
        <div class="section-label">推荐历史</div>
        <div v-if="profile.recent_recommendations && profile.recent_recommendations.length > 0">
          <div v-for="(rec, i) in profile.recent_recommendations.slice(0, 5)" :key="i" class="rec-card">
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

    <div v-else class="panel-body">
      <div class="state-empty">
        <AppIcon name="user" :size="28" class="state-icon" />
        <p>请登录后查看</p>
      </div>
    </div>

    <div class="panel-footer">
      <button class="btn-reset" :disabled="resetting || !profile" @click="handleReset">
        <AppIcon name="trash2" :size="12" />
        {{ resetting ? '重置中...' : '清除全部记忆' }}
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
  padding: 14px var(--space-4);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.panel-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--color-text);
}

.panel-header-left h3 {
  font-size: var(--text-base);
  font-weight: 600;
}

.btn-close {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}
.btn-close:hover {
  background: var(--color-surface-hover);
  color: var(--color-text);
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

/* Section */
.mem-section {
  margin-bottom: var(--space-5);
}

.section-label {
  font-size: 0.65rem;
  font-weight: 600;
  color: var(--color-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: var(--space-2);
}

/* Profile card */
.profile-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border-radius: 10px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
}

.profile-avatar {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
  font-size: var(--text-base);
  background: var(--color-primary-light);
  color: var(--color-primary);
  flex-shrink: 0;
}

.profile-info {
  min-width: 0;
}

.profile-name {
  font-weight: 600;
  font-size: var(--text-sm);
  color: var(--color-text);
}

.profile-meta {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-top: 1px;
}

/* Tags */
.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 20px;
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-size: 0.7rem;
  font-weight: 500;
  border: 1px solid transparent;
}

.tag-weight {
  font-size: 9px;
  opacity: 0.5;
}

.tag-category {
  background: transparent;
  color: var(--color-text-secondary);
  border-color: var(--color-border);
}

/* States */
.state-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-10) var(--space-4);
  text-align: center;
  color: var(--color-text-muted);
  gap: var(--space-2);
}

.state-icon {
  opacity: 0.4;
  margin-bottom: var(--space-1);
}
.state-icon.error {
  color: var(--color-error);
  opacity: 0.7;
}

.state-spinner {
  width: 24px;
  height: 24px;
  border: 2px solid var(--color-border);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
  margin-bottom: var(--space-2);
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.state-empty p {
  font-size: var(--text-sm);
}

.empty-hint {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  font-style: italic;
}

/* Recommendation cards */
.rec-card {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  margin-bottom: 6px;
}

.rec-query {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-bottom: 4px;
}

.rec-books {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.rec-book {
  font-size: 0.7rem;
  padding: 2px 8px;
  border-radius: 4px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
}

.rec-book.accepted {
  color: var(--color-success);
  border-color: var(--color-success);
}

/* Reset button */
.btn-reset {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 7px;
  border-radius: 8px;
  border: 1px solid var(--color-border);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: all 0.15s;
}
.btn-reset:hover:not(:disabled) {
  border-color: var(--color-error);
  color: var(--color-error);
  background: var(--color-error-bg);
}
.btn-reset:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
