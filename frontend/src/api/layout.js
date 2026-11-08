/** 馆藏空间布局前端 API：v5.1 直角化手动描点、目录优先定位与分类册数。 */
import client from './client'

export async function getLayout() {
  const { data } = await client.get('/layout/floors')
  return data
}

/**
 * 索书号 → 平面图位置。
 *
 * `shelfText` 是目录馆藏地原文（如「三楼嘉庚新书022架」），`shelfNumber` 是单独的架号。
 * 有馆藏地时优先用目录楼层/架号；没有时只能按索书号分类号做示意兜底。
 */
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

export async function getLayoutStats() {
  const { data } = await client.get('/layout/stats')
  return data
}
