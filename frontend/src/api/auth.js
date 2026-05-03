import client from './client'

export async function login(username, password) {
  const formData = new FormData()
  formData.append('username', username)
  formData.append('password', password)
  const { data } = await client.post('/auth/login', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}
