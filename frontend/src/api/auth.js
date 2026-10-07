/**
 * 登录接口。
 *
 * 后端用 `OAuth2PasswordRequestForm`，即 **multipart/form-data 而不是 JSON** ——
 * 改成 JSON 会在后端得到 422，而界面上只会看到一句看不懂的校验错误。
 */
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
