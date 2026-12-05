/** 登录端点 */
import client from './client'

/** 登录信息 */
export async function login(username, password) {
  const formData = new FormData()
  formData.append('username', username)
  formData.append('password', password)
  const { data } = await client.post('/auth/login', formData)
  return data
}

// 修改密码
/** changePassword信息 */
export async function changePassword(oldPassword, newPassword) {
  const { data } = await client.post('/auth/password', {
    old_password: oldPassword,
    new_password: newPassword,
  })
  return data
}

// 当前登录用户资料
/** 获取Me信息 */
export async function getMe() {
  const { data } = await client.get('/auth/me')
  return data
}

// 更新显示名、院系、专业与年级；只传需要变化的字段
/** 更新Me信息 */
export async function updateMe(payload) {
  const { data } = await client.patch('/auth/me', payload)
  return data
}
