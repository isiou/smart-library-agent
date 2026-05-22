<script setup>
import { ref, computed, onMounted } from 'vue'
import { useBookStore } from '../stores/books'
import AppIcon from '../components/common/AppIcon.vue'

const store = useBookStore()
const query = ref('')
const category = ref('')
const page = ref(1)
const pageSize = 20

const totalPages = computed(() => Math.max(1, Math.ceil(store.total / pageSize)))

onMounted(() => {
  store.search({ page: 1, size: pageSize })
})

function handleSearch() {
  page.value = 1
  store.search({ q: query.value, category: category.value, page: 1, size: pageSize })
}

function goPage(p) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  page.value = p
  store.search({ q: query.value, category: category.value, page: p, size: pageSize })
  window.scrollTo({ top: 0, behavior: 'smooth' })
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
        class="form-input search-input"
        placeholder="搜索书名、作者或ISBN..."
        @keydown.enter="handleSearch"
      />
      <select v-model="category" class="form-select" style="width: auto">
        <option v-for="c in categories" :key="c" :value="c">{{ categoryLabels[c] }}</option>
      </select>
      <button class="btn btn-primary" @click="handleSearch">搜索</button>
    </div>

    <div v-if="store.loading" class="status-msg">搜索中...</div>
    <div v-else-if="store.error" class="status-msg error">
      <span>{{ store.error }}</span>
      <button class="btn btn-secondary" style="margin-top: 8px" @click="handleSearch">重试</button>
    </div>
    <div v-else-if="store.results.length === 0" class="empty-state">
      <AppIcon name="book-open" :size="40" />
      <p>未找到相关图书，试试其他关键词</p>
    </div>

    <div v-else>
      <div class="book-grid">
        <div v-for="book in store.results" :key="book.id" class="book-card">
          <div class="card-top">
            <h3>{{ book.title }}</h3>
            <span
              class="badge"
              :class="
                book.status === 'available'
                  ? 'badge-success'
                  : book.status === 'borrowed'
                    ? 'badge-error'
                    : 'badge-warning'
              "
            >
              {{ book.status === 'available' ? '可借' : book.status === 'borrowed' ? '已借出' : '已预约' }}
            </span>
          </div>
          <div class="book-meta">
            <span v-if="book.author">{{ book.author }}</span>
            <span v-if="book.publisher">{{ book.publisher }}</span>
            <span v-if="book.isbn">ISBN {{ book.isbn }}</span>
          </div>
          <p v-if="book.description" class="book-desc">
            {{ book.description.slice(0, 150) }}{{ book.description.length > 150 ? '...' : '' }}
          </p>
          <div v-if="book.location" class="book-location">
            <AppIcon name="map-pin" :size="14" /> {{ book.location.floor }}F {{ book.location.section }}区
            {{ book.location.shelf }}架
            <span v-if="book.location.description">· {{ book.location.description }}</span>
          </div>
        </div>
      </div>

      <!-- Pagination -->
      <div v-if="totalPages > 1" class="pager">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <span class="pager-info">{{ page }} / {{ totalPages }} (共 {{ store.total }} 条)</span>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="goPage(page + 1)">
          下一页
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.book-page {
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

.book-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: var(--space-3);
}

.book-card {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  transition: box-shadow var(--transition-fast);
}

.book-card:hover {
  box-shadow: var(--shadow-md);
}

.card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.card-top h3 {
  font-size: var(--text-base);
  font-weight: 600;
}

.book-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  margin-bottom: var(--space-2);
}

.book-desc {
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  line-height: 1.6;
  margin-bottom: var(--space-3);
}

.book-location {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-sm);
  color: var(--color-text);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border-light);
}

@media (max-width: 767px) {
  .book-grid {
    grid-template-columns: 1fr;
  }

  .search-bar {
    flex-direction: column;
  }

  .search-bar .btn {
    width: 100%;
  }
}
</style>
