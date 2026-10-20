/**
 * 知识库管理页的状态。
 *
 * 列表请求做了并发去重：翻页与筛选会连续触发 `fetchEntries`，重复的同一份参数
 * 复用进行中的 Promise，避免后到的响应覆盖先到的结果。
 */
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
  // 请求序号：`_pendingRequest` 只合并同参数的并发请求，参数变了就不合并 ——
  // 于是「先发的旧参数请求后回来」仍然会覆盖新结果。序号补上这一半。
  let _requestSeq = 0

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

  async function createEntry(body) {
    const entry = await knowledgeApi.createEntry(body)
    entries.value.unshift(entry)
    total.value++
    return entry
  }

  async function updateEntry(id, body) {
    const entry = await knowledgeApi.updateEntry(id, body)
    const idx = entries.value.findIndex((e) => e.id === id)
    if (idx !== -1) entries.value[idx] = entry
    return entry
  }

  async function deleteEntry(id) {
    await knowledgeApi.deleteEntry(id)
    entries.value = entries.value.filter((e) => e.id !== id)
    total.value--
  }

  async function uploadPdf(file, category, refine = false, refineProvider = '') {
    return await knowledgeApi.uploadPdf(file, category, refine, refineProvider)
  }

  async function importWechat(body) {
    const entry = await knowledgeApi.importWechat(body)
    entries.value.unshift(entry)
    total.value++
    return entry
  }

  async function reindexEntry(id) {
    await knowledgeApi.reindexEntry(id)
    const idx = entries.value.findIndex((e) => e.id === id)
    if (idx !== -1) entries.value[idx].is_vectorized = true
  }

  async function reindexAll() {
    const result = await knowledgeApi.reindexAll()
    await fetchEntries()
    return result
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
    uploadPdf,
    importWechat,
    reindexEntry,
    reindexAll,
  }
})
