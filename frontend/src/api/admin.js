/** 管理仪表盘前端 API：概览统计与图书 / 用户 / 借阅管理 */
import client from './client'

// 全部端点由后端 `require_admin` 把关；分页参数与 PagerBar 的 page / size 对齐

// 概览统计（馆藏 / 知识 / 借阅 / 会话 / 用户总量）
/** 获取管理员Stats信息 */
export async function getAdminStats() {
  const { data } = await client.get('/admin/stats')
  return data
}

// 图书管理

// 馆藏位置选项，按楼层、区域、架位排序
/** 列出管理员Locations信息 */
export async function listAdminLocations() {
  const { data } = await client.get('/admin/locations')
  return data
}

// 分页列出图书
/** 列出管理员图书信息 */
export async function listAdminBooks({ q = '', page = 1, size = 50 } = {}) {
  const { data } = await client.get('/admin/books', { params: { q, page, size } })
  return data
}

/** 创建图书信息 */
export async function createBook(payload) {
  const { data } = await client.post('/admin/books', payload)
  return data
}

/** 更新图书信息 */
export async function updateBook(id, payload) {
  const { data } = await client.put(`/admin/books/${id}`, payload)
  return data
}

/** 删除图书信息 */
export async function deleteBook(id) {
  const { data } = await client.delete(`/admin/books/${id}`)
  return data
}

// 用户管理

// 分页列出用户
/** 列出管理员用户信息 */
export async function listAdminUsers({ page = 1, size = 50 } = {}) {
  const { data } = await client.get('/admin/users', { params: { page, size } })
  return data
}

/** 创建用户信息 */
export async function createUser(payload) {
  const { data } = await client.post('/admin/users', payload)
  return data
}

/** 更新用户信息 */
export async function updateUser(id, payload) {
  const { data } = await client.put(`/admin/users/${id}`, payload)
  return data
}

/** 重置用户Password信息 */
export async function resetUserPassword(id, newPassword) {
  const { data } = await client.post(`/admin/users/${id}/reset-password`, {
    new_password: newPassword,
  })
  return data
}

// 索引管理

// 三类 Chroma 集合的索引状态、孤儿向量与最近任务
/** 获取索引状态 */
export async function getIndexStatus() {
  const { data } = await client.get('/admin/indexes/status')
  return data
}

// 逐条安全重建一个集合；特藏会包含归档条目
/** rebuild索引信息 */
export async function rebuildIndex(collection) {
  const { data } = await client.post(`/admin/indexes/${collection}/rebuild`)
  return data
}

// 重建全部：先清空目标集合，再在后台重建
/** rebuildIndexes信息 */
export async function rebuildAllIndexes(includeSpecial) {
  const { data } = await client.post('/admin/indexes/rebuild-all', {
    include_special: includeSpecial,
    confirm: 'REBUILD_ALL_INDEXES',
  })
  return data
}

/** 获取索引Job信息 */
export async function getIndexJob(jobId) {
  const { data } = await client.get(`/admin/indexes/jobs/${jobId}`)
  return data
}

// 删除数据库已不存在条目的孤儿向量；归档特藏向量不属于孤儿
/** 清理OrphanVectors信息 */
export async function cleanOrphanVectors() {
  const { data } = await client.post('/admin/indexes/clean-orphans')
  return data
}

// 借阅管理

// 分页列出全部借阅记录
/** 列出管理员Borrowing信息 */
export async function listAdminBorrowing({ page = 1, size = 50 } = {}) {
  const { data } = await client.get('/admin/borrowing', { params: { page, size } })
  return data
}

// 确认归还
/** returnBorrowing信息 */
export async function returnBorrowing(id) {
  const { data } = await client.post(`/admin/borrowing/${id}/return`)
  return data
}
