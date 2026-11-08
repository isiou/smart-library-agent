/**
 * 登录端点。
 *
 * 后端用 `OAuth2PasswordRequestForm`，即 multipart/form-data 而不是 JSON ——
 * 改成 JSON 会在后端得到 422，而界面上只会看到一句看不懂的校验错误。
 */
import client from './client'

export async function login(username, password) {
  const formData = new FormData()
  formData.append('username', username)
  formData.append('password', password)
  const { data } = await client.post('/auth/login', formData)
  return data
}

/**
 * 修改密码。
 *
 * 体为 `{ old_password, new_password }`；成功后后端会吊销该账号的全部会话，
 * 调用方必须随即清除本地凭据并拉起登录框（见 SideBar 的提交流程）。
 * 失败文案：400「原密码不正确」、422 长度校验 —— 都走 `extractErrorMessage` 的
 * detail 通道，不在前端二次包装。
 */
export async function changePassword(oldPassword, newPassword) {
  const { data } = await client.post('/auth/password', {
    old_password: oldPassword,
    new_password: newPassword,
  })
  return data
}

/** 当前登录用户资料。 */
export async function getMe() {
  const { data } = await client.get('/auth/me')
  return data
}

/** 更新显示名、院系、专业与年级；只传需要变化的字段。 */
export async function updateMe(payload) {
  const { data } = await client.patch('/auth/me', payload)
  return data
}
