/**
 * 借阅记录页的状态：一次拉全量，前端不做分页（单个读者的记录量有限）。
 *
 * 状态文案与徽章样式不在这一层决定，见 `utils/displayLabels.js` 的 BORROW_STATUS。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as borrowingApi from '../api/borrowing'
import { extractErrorMessage } from '../api/client'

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
      error.value = extractErrorMessage(e)
    } finally {
      loading.value = false
    }
  }

  return { records, loading, error, fetchRecords }
})
