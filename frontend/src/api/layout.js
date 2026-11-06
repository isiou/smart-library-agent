/** 馆藏空间布局前端 API：四层平面几何、索书号定位与分类册数。 */
import client from './client'

export async function getLayout() {
  const { data } = await client.get('/layout/floors')
  return data
}

/**
 * 索书号 → 平面图位置。
 *
 * `shelfText` 是线上 OPAC 的馆藏地原文（如「四楼嘉庚新书45架」）。
 * 给了就定位到具体架号，不给只到分类区间 —— 后者是本地馆藏能提供的上限。
 */
export async function locateBook({ callNo, shelfText = '' } = {}) {
  const { data } = await client.get('/layout/locate', {
    params: { call_no: callNo || undefined, shelf_text: shelfText || undefined },
  })
  return data
}

export async function getLayoutStats() {
  const { data } = await client.get('/layout/stats')
  return data
}
