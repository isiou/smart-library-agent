/**
 * 借阅记录页的状态：一次拉全量，前端不做分页（单个读者的记录量有限）。
 *
 * 状态文案与徽章样式不在这一层决定，见 `utils/displayLabels.js` 的 BORROW_STATUS。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as borrowingApi from '../api/borrowing'
import { extractErrorMessage } from '../api/client'
import { useAuthStore } from './auth'

export const useBorrowingStore = defineStore('borrowing', () => {
  const records = ref([])
  const loading = ref(false)
  const error = ref(null)
  let fetchSeq = 0
  let ownerKey = ''

  function currentOwner() {
    const auth = useAuthStore()
    return auth.user?.id || auth.user?.username || ''
  }

  async function fetchRecords() {
    const owner = currentOwner()
    const ticket = ++fetchSeq
    // 换号后即使当前页面没有挂载 watcher，也不能把上一位用户的记录留在内存里。
    if (owner !== ownerKey) {
      records.value = []
      error.value = null
      ownerKey = owner
    }
    loading.value = true
    error.value = null
    try {
      const data = await borrowingApi.getMyBorrowing()
      if (ticket !== fetchSeq || owner !== currentOwner()) return
      records.value = data
    } catch (e) {
      if (ticket !== fetchSeq || owner !== currentOwner()) return
      error.value = extractErrorMessage(e)
    } finally {
      if (ticket === fetchSeq) loading.value = false
    }
  }

  /** 身份切换时先清空本地上一位用户的记录，再按需重新拉取。 */
  function reset() {
    fetchSeq += 1
    ownerKey = ''
    records.value = []
    error.value = null
    loading.value = false
  }

  return { records, loading, error, fetchRecords, reset }
})
