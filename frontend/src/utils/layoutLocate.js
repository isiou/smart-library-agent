/**
 * 构造馆藏布局页的复本定位查询。
 *
 * `shelf` 保留馆藏地原文，供布局页解析楼层；`shelf_number` 单独保留复本架号，
 * 供同一分类的多个书架段精确匹配。两者都由复本记录提供，不用书目级数据代替。
 */
export function buildHoldingLocateQuery(holding, fallbackCallNo = '') {
  const callNo = String(holding?.call_no || fallbackCallNo || '').trim()
  const shelfText = [holding?.location, holding?.shelf].filter(Boolean).join(' ').trim()
  if (!callNo && !shelfText) return null
  const query = {}
  if (callNo) query.call_no = callNo
  if (shelfText) query.shelf = shelfText
  if (holding?.shelf) query.shelf_number = String(holding.shelf).trim()
  return query
}
