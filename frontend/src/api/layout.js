/** 馆藏空间布局前端 API：v5.1 直角化手动描点、目录优先定位与分类册数 */
import client from './client'

/** 获取架位信息 */
export async function getLayout() {
  const { data } = await client.get('/layout/floors')
  return data
}

// 索书号 → 平面图位置
/** locate图书信息 */
export async function locateBook({ callNo, shelfText = '', shelfNumber = '' } = {}) {
  const { data } = await client.get('/layout/locate', {
    params: {
      call_no: callNo || undefined,
      shelf_text: shelfText || undefined,
      shelf_number: shelfNumber || undefined,
    },
  })
  return data
}

/** 获取架位Stats信息 */
export async function getLayoutStats() {
  const { data } = await client.get('/layout/stats')
  return data
}
