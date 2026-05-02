<script setup>
import { ref, onMounted } from 'vue'
import { searchRegulations } from '../api/regulations'

const regulations = ref([])
const total = ref(0)
const loading = ref(false)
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
  try {
    const data = await searchRegulations({ q: query.value, category: category.value, size: 20 })
    regulations.value = data.items
    total.value = data.total
  } catch (e) {
    console.error(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="regulation-page">
    <div class="search-bar">
      <input v-model="query" type="text" placeholder="搜索规章制度..." @keydown.enter="doSearch" />
      <select v-model="category">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn-search" @click="doSearch">搜索</button>
    </div>

    <div v-if="loading" class="status">搜索中...</div>
    <div v-else-if="regulations.length === 0" class="status">未找到相关规章制度</div>

    <div v-else class="reg-list">
      <div v-for="reg in regulations" :key="reg.id" class="reg-card" @click="selectedReg = reg">
        <div class="reg-header">
          <h3>{{ reg.title }}</h3>
          <span class="reg-category">{{ categoryLabels[reg.category] || reg.category }}</span>
        </div>
        <p class="reg-preview">
          {{ reg.content?.slice(0, 200) }}{{ reg.content?.length > 200 ? '...' : '' }}
        </p>
        <div class="reg-footer">
          <span v-if="reg.effective_date">生效日期: {{ reg.effective_date }}</span>
        </div>
      </div>
    </div>

    <!-- Detail Modal -->
    <div v-if="selectedReg" class="modal-overlay" @click.self="selectedReg = null">
      <div class="modal-box">
        <h2>{{ selectedReg.title }}</h2>
        <span class="reg-category">{{ categoryLabels[selectedReg.category] || selectedReg.category }}</span>
        <div class="modal-body">{{ selectedReg.content }}</div>
        <div class="modal-footer">
          <span v-if="selectedReg.effective_date">生效日期: {{ selectedReg.effective_date }}</span>
          <button @click="selectedReg = null">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.regulation-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.search-bar {
  display: flex;
  gap: 10px;
}
.search-bar input {
  flex: 1;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 15px;
  background: var(--bg-card);
  color: var(--text);
  outline: none;
}
.search-bar input:focus {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.search-bar select {
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 14px;
  background: var(--bg-card);
  color: var(--text);
}
.btn-search {
  padding: 10px 24px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 14px;
  font-weight: 500;
}
.status {
  text-align: center;
  color: var(--text-secondary);
  padding: 40px 0;
  font-size: 15px;
}

.reg-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.reg-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  cursor: pointer;
  transition: box-shadow 0.15s;
}
.reg-card:hover {
  box-shadow: var(--shadow);
}
.reg-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}
.reg-header h3 {
  font-size: 16px;
  flex: 1;
}
.reg-category {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
  background: #dbeafe;
  color: #1e40af;
}
.reg-preview {
  font-size: 14px;
  color: var(--text-secondary);
  line-height: 1.6;
}
.reg-footer {
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-light);
}

.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.modal-box {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 24px;
  max-width: 680px;
  width: 90vw;
  max-height: 80vh;
  overflow-y: auto;
}
.modal-box h2 {
  font-size: 20px;
  margin-bottom: 8px;
}
.modal-body {
  margin: 16px 0;
  font-size: 15px;
  line-height: 1.8;
  white-space: pre-wrap;
}
.modal-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
  color: var(--text-secondary);
}
.modal-footer button {
  padding: 8px 20px;
  border: none;
  border-radius: var(--radius);
  background: var(--primary);
  color: #fff;
  font-size: 14px;
}
</style>
