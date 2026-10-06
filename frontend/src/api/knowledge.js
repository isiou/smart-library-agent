import client from './client'

// Reindex/import run synchronously on the server and embed every entry, so the
// shared 30s timeout is too short. 0 disables the client-side timeout.
const LONG_REQUEST = { timeout: 0 }

export async function listEntries(params = {}) {
  const { data } = await client.get('/knowledge', { params })
  return data
}

export async function getEntry(id) {
  const { data } = await client.get(`/knowledge/${id}`)
  return data
}

export async function createEntry(body) {
  const { data } = await client.post('/knowledge', body)
  return data
}

export async function updateEntry(id, body) {
  const { data } = await client.put(`/knowledge/${id}`, body)
  return data
}

export async function deleteEntry(id) {
  const { data } = await client.delete(`/knowledge/${id}`)
  return data
}

export async function uploadPdf(file, category = 'general', refine = false, refineProvider = '') {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  // Always send the flag. Previously nothing was sent when the toggle was off,
  // so the server's `refine: bool = Form(True)` default won and the switch did
  // nothing — PDFs were refined (and billed) even with it turned off.
  form.append('refine', refine ? 'true' : 'false')
  if (refine) {
    // Empty means "use the server's REFINE_PROVIDER setting".
    if (refineProvider) form.append('refine_provider', refineProvider)
  }
  const { data } = await client.post('/knowledge/upload-pdf', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function importWechat(body) {
  const { data } = await client.post('/knowledge/import-wechat', body, LONG_REQUEST)
  return data
}

export async function reindexEntry(id) {
  const { data } = await client.post(`/knowledge/${id}/reindex`)
  return data
}

export async function reindexAll() {
  // Embedding every entry is synchronous server-side and can far exceed the 30s
  // default, which aborted the client while the server kept working.
  const { data } = await client.post('/knowledge/reindex-all', null, LONG_REQUEST)
  return data
}
