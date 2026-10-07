/**
 * 借阅记录接口。
 *
 * 返回记录的 `status` 是 borrowed / returned / overdue / returned_late，
 * 文案与徽章样式统一由 `utils/displayLabels.js` 的 `BORROW_STATUS` 提供。
 */
import client from './client'

export async function getMyBorrowing() {
  const { data } = await client.get('/borrowing/my')
  return data
}
