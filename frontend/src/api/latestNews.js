import client from './client'

export async function listLatestNews({ category = '', q = '', includeUnpublished = false, page = 1, size = 20 } = {}) {
  const { data } = await client.get('/latest-news', {
    params: { category, q, include_unpublished: includeUnpublished, page, size },
  })
  return data
}

export async function getLatestNews(id) {
  const { data } = await client.get(`/latest-news/${id}`)
  return data
}

export async function getLatestNewsStatus() {
  const { data } = await client.get('/latest-news/admin/status')
  return data
}

export async function syncLatestNews() {
  const { data } = await client.post('/latest-news/sync', null, { timeout: 0 })
  return data
}

export async function updateLatestNews(id, payload) {
  const { data } = await client.put(`/latest-news/${id}`, payload)
  return data
}
