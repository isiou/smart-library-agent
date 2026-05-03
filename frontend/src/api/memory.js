import client from './client'

export async function getProfile() {
  const { data } = await client.get('/memory/profile')
  return data
}

export async function getContext(contextType = 'persistent') {
  const { data } = await client.get('/memory/context', { params: { context_type: contextType } })
  return data
}

export async function updateContext(contextType, data_) {
  const { data } = await client.post('/memory/context', { context_type: contextType, data: data_ })
  return data
}

export async function persistContext() {
  const { data } = await client.post('/memory/context/persist')
  return data
}

export async function clearContext() {
  const { data } = await client.post('/memory/context/clear')
  return data
}

export async function resetMemory() {
  const { data } = await client.delete('/memory/reset')
  return data
}

export async function sendFeedback(bookTitle, interested) {
  const { data } = await client.post('/memory/recommendation/feedback', {
    book_title: bookTitle,
    interested,
  })
  return data
}
