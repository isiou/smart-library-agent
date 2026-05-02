import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as booksApi from '../api/books'

export const useBookStore = defineStore('books', () => {
  const results = ref([])
  const total = ref(0)
  const loading = ref(false)
  const error = ref(null)
  const selectedBook = ref(null)
  const location = ref(null)

  async function search(params = {}) {
    loading.value = true
    error.value = null
    try {
      const data = await booksApi.searchBooks(params)
      results.value = data.items
      total.value = data.total
    } catch (e) {
      error.value = e.response?.data?.detail || e.message
    } finally {
      loading.value = false
    }
  }

  async function getDetail(id) {
    loading.value = true
    try {
      selectedBook.value = await booksApi.getBook(id)
    } catch (e) {
      error.value = e.response?.data?.detail || e.message
    } finally {
      loading.value = false
    }
  }

  async function getLocation(id) {
    try {
      location.value = await booksApi.getBookLocation(id)
    } catch (e) {
      error.value = e.response?.data?.detail || e.message
    }
  }

  return { results, total, loading, error, selectedBook, location, search, getDetail, getLocation }
})
