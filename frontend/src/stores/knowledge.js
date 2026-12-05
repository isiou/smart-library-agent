/** 知识库管理页的状态 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as knowledgeApi from '../api/knowledge'
import { extractErrorMessage } from '../api/client'

export const useKnowledgeStore = defineStore('knowledge', () => {
  const entries = ref([])
  const loading = ref(false)
  const error = ref(null)
  const total = ref(0)
  let _pendingRequest = null
  // 请求序号：`_pendingRequest` 只合并同参数的并发请求，序号确保旧参数的迟到响应不覆盖新结果
  let _requestSeq = 0

  /**
   * 抓取Entries信息
   *
   * @param params 参数值
   *
   * @returns 处理结果
   */
  async function fetchEntries(params = {}) {
    const key = JSON.stringify(params)
    if (_pendingRequest && _pendingRequest.key === key) return _pendingRequest.promise
    const ticket = ++_requestSeq
    loading.value = true
    error.value = null
    const promise = knowledgeApi.listEntries(params)
    _pendingRequest = { key, promise }
    try {
      const result = await promise
      if (ticket !== _requestSeq) return
      entries.value = result.items
      total.value = result.total
    } catch (e) {
      if (ticket !== _requestSeq) return
      error.value = extractErrorMessage(e)
    } finally {
      if (ticket === _requestSeq) loading.value = false
      if (_pendingRequest?.promise === promise) _pendingRequest = null
    }
  }

  /** 创建Entry信息 */
  async function createEntry(body) {
    const entry = await knowledgeApi.createEntry(body)
    entries.value.unshift(entry)
    total.value++
    return entry
  }

  /** 更新Entry信息 */
  async function updateEntry(id, body) {
    const entry = await knowledgeApi.updateEntry(id, body)
    const idx = entries.value.findIndex((e) => e.id === id)
    if (idx !== -1) entries.value[idx] = entry
    return entry
  }

  /** 删除Entry信息 */
  async function deleteEntry(id) {
    await knowledgeApi.deleteEntry(id)
    entries.value = entries.value.filter((e) => e.id !== id)
    total.value--
  }

  /** importWechat信息 */
  async function importWechat(body) {
    const entry = await knowledgeApi.importWechat(body)
    entries.value.unshift(entry)
    total.value++
    return entry
  }

  /** reindexEntry信息 */
  async function reindexEntry(id) {
    await knowledgeApi.reindexEntry(id)
    const idx = entries.value.findIndex((e) => e.id === id)
    if (idx !== -1) entries.value[idx].is_vectorized = true
  }

  return {
    entries,
    loading,
    error,
    total,
    fetchEntries,
    createEntry,
    updateEntry,
    deleteEntry,
    importWechat,
    reindexEntry,
  }
})
