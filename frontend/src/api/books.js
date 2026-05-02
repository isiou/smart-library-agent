import client from './client'

export async function searchBooks(params = {}) {
  const { data } = await client.get('/books/search', { params })
  return data
}

export async function getBook(id) {
  const { data } = await client.get(`/books/${id}`)
  return data
}

export async function getBookLocation(id) {
  const { data } = await client.get(`/books/${id}/location`)
  return data
}
