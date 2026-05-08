import client from './client'

export async function listEntries(params = {}) {
  const { data } = await client.get('/knowledge', { params })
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

export async function uploadPdf(
  file,
  category = 'general',
  refine = false,
  refineProvider = 'ollama',
  apiKey = '',
) {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  if (refine) {
    form.append('refine', 'true')
    form.append('refine_provider', refineProvider)
    if (refineProvider === 'deepseek' && apiKey) {
      form.append('deepseek_api_key', apiKey)
    }
  }
  const { data } = await client.post('/knowledge/upload-pdf', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function importWechat(body) {
  const { data } = await client.post('/knowledge/import-wechat', body)
  return data
}

export async function reindexEntry(id) {
  const { data } = await client.post(`/knowledge/${id}/reindex`)
  return data
}

export async function reindexAll() {
  const { data } = await client.post('/knowledge/reindex-all')
  return data
}
