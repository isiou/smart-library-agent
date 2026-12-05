/** 构造馆藏布局页的复本定位查询 */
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
