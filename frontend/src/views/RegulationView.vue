<script setup>
import { ref, onMounted } from 'vue'
import { searchRegulations } from '../api/regulations'
import AppIcon from '../components/common/AppIcon.vue'

const regulations = ref([])
const total = ref(0)
const loading = ref(false)
const error = ref(null)
const query = ref('')
const category = ref('')
const selectedReg = ref(null)

const categories = ['', 'borrowing', 'conduct', 'hours', 'membership']
const categoryLabels = {
  '': '全部分类',
  borrowing: '借阅规则',
  conduct: '行为规范',
  hours: '开放时间',
  membership: '会员制度',
}

onMounted(() => {
  doSearch()
})

async function doSearch() {
  loading.value = true
  error.value = null
  try {
    const data = await searchRegulations({ q: query.value, category: category.value, size: 20 })
    regulations.value = data.items
    total.value = data.total
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '搜索失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="regulation-page">
    <div class="search-bar">
      <input
        v-model="query"
        type="text"
        class="form-input search-input"
        placeholder="搜索规章制度..."
        @keydown.enter="doSearch"
      />
      <select v-model="category" class="form-select" style="width: auto">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn btn-primary" @click="doSearch">搜索</button>
    </div>

    <div v-if="loading" class="status-msg">搜索中...</div>
    <div v-else-if="error" class="status-msg error">
      <span>{{ error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="doSearch">重试</button>
    </div>
    <div v-else-if="regulations.length === 0" class="empty-state">
      <AppIcon name="clipboard-list" :size="40" />
      <p>未找到相关规章制度</p>
    </div>

    <div v-else class="reg-list">
      <div v-for="reg in regulations" :key="reg.id" class="reg-card" @click="selectedReg = reg">
        <div class="reg-header">
          <h3>{{ reg.title }}</h3>
          <span class="badge badge-info">{{ categoryLabels[reg.category] || reg.category }}</span>
        </div>
        <p class="reg-preview">
          {{ reg.content?.slice(0, 200) }}{{ reg.content?.length > 200 ? '...' : '' }}
        </p>
        <div class="reg-footer">
          <span v-if="reg.effective_date">生效日期: {{ reg.effective_date }}</span>
        </div>
      </div>
    </div>

    <teleport to="body">
      <div v-if="selectedReg" class="modal-overlay" @click.self="selectedReg = null">
        <div class="modal-panel" style="max-width: 700px">
          <h2 style="font-size: var(--text-xl); margin-bottom: 4px">{{ selectedReg.title }}</h2>
          <span class="badge badge-info" style="margin-bottom: 16px; display: inline-block">
            {{ categoryLabels[selectedReg.category] || selectedReg.category }}
          </span>
          <div class="reg-content">{{ selectedReg.content }}</div>
          <div class="modal-actions">
            <span
              v-if="selectedReg.effective_date"
              style="color: var(--color-text-muted); font-size: var(--text-sm)"
            >
              生效日期: {{ selectedReg.effective_date }}
            </span>
            <button class="btn btn-secondary" @click="selectedReg = null">关闭</button>
          </div>
        </div>
      </div>
    </teleport>
  </div>
</template>

<style scoped>
.regulation-page {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.search-bar {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.search-input {
  flex: 1;
  min-width: 200px;
}

.reg-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.reg-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  cursor: pointer;
  transition: box-shadow var(--transition-fast);
}
.reg-card:hover {
  box-shadow: var(--shadow-md);
}

.reg-header {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.reg-header h3 {
  font-size: var(--text-base);
  font-weight: 600;
  flex: 1;
}

.reg-preview {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.reg-footer {
  margin-top: var(--space-3);
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}

.reg-content {
  font-size: var(--text-base);
  line-height: 1.8;
  white-space: pre-wrap;
  margin: var(--space-4) 0;
  color: var(--color-text);
}

.modal-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}

@media (max-width: 767px) {
  .search-bar {
    flex-direction: column;
  }
  .search-bar .btn {
    width: 100%;
  }
}
</style>
