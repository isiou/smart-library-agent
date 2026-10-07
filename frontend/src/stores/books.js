/**
 * 图书检索页的状态：结果、分页、分类，以及单册的架位查询。
 *
 * `location` / `getLocation` 供 `BookSearchView` 展开架位用：后端
 * `GET /books/{id}/location` 经 `format_location()` 把没有 Location 行的
 * 45 万册导入馆藏回退成「按索书号排架」，否则整片真实馆藏都显示「位置未录入」。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as booksApi from '../api/books'
import { extractErrorMessage } from '../api/client'

export const useBookStore = defineStore('books', () => {
  const results = ref([])
  const total = ref(0)
  const loading = ref(false)
  const error = ref(null)
  const location = ref(null)
  // 真实馆藏分类，由 GET /books/categories 提供。空数组 = 尚未加载。
  const categories = ref([])

  async function loadCategories() {
    if (categories.value.length) return
    try {
      categories.value = await booksApi.listCategories()
    } catch (e) {
      // 分类拉取失败不该让整页报错：下拉框退化为「全部分类」仍然可用。
      error.value = extractErrorMessage(e)
    }
  }

  async function search(params = {}) {
    loading.value = true
    error.value = null
    try {
      const data = await booksApi.searchBooks(params)
      results.value = data.items
      total.value = data.total
    } catch (e) {
      error.value = extractErrorMessage(e)
    } finally {
      loading.value = false
    }
  }

  async function getLocation(id) {
    try {
      location.value = await booksApi.getBookLocation(id)
    } catch (e) {
      error.value = extractErrorMessage(e)
    }
  }

  return {
    results,
    total,
    loading,
    error,
    location,
    categories,
    search,
    getLocation,
    loadCategories,
  }
})
