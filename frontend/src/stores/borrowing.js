import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as borrowingApi from '../api/borrowing'

export const useBorrowingStore = defineStore('borrowing', () => {
  const records = ref([])
  const loading = ref(false)
  const error = ref(null)

  async function fetchRecords() {
    loading.value = true
    error.value = null
    try {
      records.value = await borrowingApi.getMyBorrowing()
    } catch (e) {
      error.value = e.response?.data?.detail || e.message
    } finally {
      loading.value = false
    }
  }

  return { records, loading, error, fetchRecords }
})
