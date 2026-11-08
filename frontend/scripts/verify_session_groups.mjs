/**
 * 会话分组边界：置顶优先、今天/昨天/7天内/更早，以及空列表。
 */
import assert from 'node:assert/strict'
import { daysAgo, groupSessions } from '../src/utils/sessionGroups.js'

const now = new Date('2026-11-08T12:00:00+08:00')
const session = (id, iso, pinned = false) => ({
  id,
  title: id,
  pinned,
  updated_at: iso,
  created_at: iso,
})

assert.equal(daysAgo('2026-11-08T09:00:00+08:00', now), 0)
assert.equal(daysAgo('2026-11-07T23:00:00+08:00', now), 1)
assert.equal(daysAgo('2026-11-03T10:00:00+08:00', now), 5)
assert.equal(daysAgo('2026-11-08T23:59:59+08:00', now), 0)
assert.equal(daysAgo('2026-11-09T00:01:00+08:00', now), -1)

const groups = groupSessions(
  [
    session('pinned-old', '2025-01-01T10:00:00+08:00', true),
    session('today', '2026-11-08T09:00:00+08:00'),
    session('yesterday', '2026-11-07T23:00:00+08:00'),
    session('week', '2026-11-03T10:00:00+08:00'),
    session('earlier', '2026-10-01T10:00:00+08:00'),
  ],
  now,
)

assert.deepEqual(
  groups.map((group) => group.key),
  ['pinned', 'today', 'yesterday', 'week', 'earlier'],
)
assert.deepEqual(
  groups.map((group) => group.label),
  ['置顶', '今天', '昨天', '7天内', '更早'],
)
assert.deepEqual(
  groups.map((group) => group.items.map((item) => item.id)),
  [['pinned-old'], ['today'], ['yesterday'], ['week'], ['earlier']],
)
assert.deepEqual(groupSessions([], now), [])
assert.deepEqual(groupSessions(null, now), [])

console.log('[OK] 会话分组（置顶 / 今天 / 昨天 / 7天内 / 更早 / 空列表）')
