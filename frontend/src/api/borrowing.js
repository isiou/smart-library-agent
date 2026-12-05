/** 借阅记录端点 */
import client from './client'

/** 获取MyBorrowing信息 */
export async function getMyBorrowing() {
  const { data } = await client.get('/borrowing/my')
  return data
}
