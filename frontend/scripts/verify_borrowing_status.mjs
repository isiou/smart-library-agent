import assert from 'node:assert/strict'
import { displayBorrowStatus, isOverdue } from '../src/utils/borrowing.js'

const dueToday = '2026-10-24'
const dueYesterday = '2026-10-23'
// 构造为明确的北京时间，避免守卫在不同时区的机器上得出不同日期。
const morning = new Date('2026-10-24T09:00:00+08:00')
const lateNight = new Date('2026-10-24T23:59:00+08:00')

assert.equal(isOverdue(dueToday, 'borrowed', morning), false, '到期日 09:00 不应显示逾期')
assert.equal(isOverdue(dueToday, 'borrowed', lateNight), false, '到期日 23:59 不应显示逾期')
assert.equal(isOverdue(dueYesterday, 'borrowed', morning), true, '昨天到期应显示逾期')
assert.equal(isOverdue(dueYesterday, 'returned', morning), false, '已归还不应显示逾期')
assert.equal(isOverdue('', 'borrowed', morning), false, '无到期日不应显示逾期')
assert.equal(displayBorrowStatus({ due_date: dueToday, status: 'borrowed' }, morning), 'borrowed')
assert.equal(displayBorrowStatus({ due_date: dueYesterday, status: 'borrowed' }, morning), 'overdue')

console.log('[OK] 借阅到期日边界（到期日当天不误报逾期）')
