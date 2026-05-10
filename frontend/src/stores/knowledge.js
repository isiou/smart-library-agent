import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as knowledgeApi from '../api/knowledge'

export const useKnowledgeStore = defineStore('knowledge', () => {
  const entries = ref([])
  const loading = ref(false)
  const error = ref(null)
  const total = ref(0)
  let _pendingRequest = null

  async function fetchEntries(params = {}) {
    // Deduplicate concurrent requests — reuse in-flight promise
    const key = JSON.stringify(params)
    if (_pendingRequest && _pendingRequest.key === key) return _pendingRequest.promise
    loading.value = true
    error.value = null
    const promise = knowledgeApi.listEntries(params)
    _pendingRequest = { key, promise }
    try {
      const result = await promise
      entries.value = result.items
      total.value = result.total
    } catch (e) {
      error.value = e.response?.data?.detail || e.message
    } finally {
      loading.value = false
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

  async function uploadPdf(file, category, refine = false, refineProvider = 'ollama', apiKey = '') {
    return await knowledgeApi.uploadPdf(file, category, refine, refineProvider, apiKey)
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
