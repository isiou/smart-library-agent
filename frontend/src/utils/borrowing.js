/** 借阅状态展示规则 */
import { beijingDateKey } from './format.js'

/** 是否已逾期：状态是借阅中且到期日早于北京时间今天 */
export function isOverdue(dueDate, status, now = new Date()) {
  if (status !== 'borrowed' || !dueDate) return false
  const dueDay = String(dueDate).slice(0, 10)
  return dueDay < beijingDateKey(now)
}

/** 借阅记录的展示状态：逾期由到期日推导，其余取记录自带的 `status` */
export function displayBorrowStatus(record, now = new Date()) {
  return isOverdue(record?.due_date, record?.status, now) ? 'overdue' : record?.status
}
