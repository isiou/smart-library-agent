/**
 * 借阅状态展示规则。
 *
 * `due_date` 是纯日期（没有时区）。不能用 `new Date('YYYY-MM-DD')` 与当前时刻比较：
 * 它会被解析成 UTC 零点，在 UTC+8 的到期日 08:00 就误报逾期。
 */
export function isOverdue(dueDate, status, now = new Date()) {
  if (status !== 'borrowed' || !dueDate) return false
  const dueDay = String(dueDate).slice(0, 10)
  const today = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-')
  return dueDay < today
}

export function displayBorrowStatus(record, now = new Date()) {
  return isOverdue(record?.due_date, record?.status, now) ? 'overdue' : record?.status
}
