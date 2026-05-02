<script setup>
import { ref, onMounted } from 'vue'
import { useBookStore } from '../stores/books'

const store = useBookStore()
const query = ref('')
const category = ref('')

onMounted(() => {
  store.search({ size: 20 })
})

function handleSearch() {
  store.search({ q: query.value, category: category.value, size: 20 })
}

const categories = ['', 'fiction', 'science', 'history', 'literature', 'technology', 'philosophy', 'art']
const categoryLabels = {
  '': '全部分类',
  fiction: '小说',
  science: '科学',
  history: '历史',
  literature: '文学',
  technology: '技术',
  philosophy: '哲学',
  art: '艺术',
}
</script>

<template>
  <div class="book-page">
    <div class="search-bar">
      <input
        v-model="query"
        type="text"
        placeholder="搜索书名、作者或ISBN..."
        @keydown.enter="handleSearch"
      />
      <select v-model="category">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn-search" @click="handleSearch">搜索</button>
    </div>

    <div v-if="store.loading" class="status">搜索中...</div>
    <div v-else-if="store.error" class="status error">{{ store.error }}</div>
    <div v-else-if="store.results.length === 0" class="status">未找到相关图书</div>

    <div v-else class="book-grid">
      <div v-for="book in store.results" :key="book.id" class="book-card">
        <h3>{{ book.title }}</h3>
        <div class="book-meta">
          <span v-if="book.author">作者: {{ book.author }}</span>
          <span v-if="book.isbn">ISBN: {{ book.isbn }}</span>
          <span v-if="book.publisher">出版社: {{ book.publisher }}</span>
        </div>
        <p v-if="book.description" class="book-desc">
          {{ book.description?.slice(0, 120) }}{{ book.description?.length > 120 ? '...' : '' }}
        </p>
        <div class="book-footer">
          <span class="status-badge" :class="book.status">
            {{ book.status === 'available' ? '可借' : book.status === 'borrowed' ? '已借出' : '已预约' }}
          </span>
          <span v-if="book.location" class="location">
            📍 {{ book.location.floor }}F {{ book.location.section }}区 {{ book.location.shelf }}架
          </span>
          <span v-if="book.location?.description" class="loc-desc">{{ book.location.description }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.book-page {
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
.status.error {
  color: var(--error);
}
.book-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 14px;
}
.book-card {
  background: var(--bg-card);
  border-radius: var(--radius);
  padding: 16px;
  box-shadow: var(--shadow);
  border: 1px solid var(--border);
}
.book-card h3 {
  font-size: 16px;
  margin-bottom: 8px;
}
.book-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 8px;
}
.book-desc {
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 10px;
  line-height: 1.5;
}
.book-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
.status-badge {
  padding: 2px 10px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: 500;
}
.status-badge.available {
  background: #d1fae5;
  color: #065f46;
}
.status-badge.borrowed {
  background: #fee2e2;
  color: #991b1b;
}
.status-badge.reserved {
  background: #fef3c7;
  color: #92400e;
}
.location {
  color: var(--text);
}
.loc-desc {
  color: var(--text-light);
  font-size: 12px;
}
</style>
