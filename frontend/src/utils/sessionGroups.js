/**
 * 会话列表分组：置顶优先，其余按北京时间分为 今天 / 昨天 / 7天内 / 更早。
 *
 * 分组是纯函数，`verify_session_groups.mjs` 直接验证边界；组件只负责渲染，
 * 不再各自计算日期差。
 */
import { beijingDateKey } from './format.js'

/** 距今天数；无效日期按 0（今天）处理。 */
export function daysAgo(iso, now = new Date()) {
  if (!iso) return 0
  const today = beijingDateKey(now)
  const then = beijingDateKey(iso)
  if (!then) return 0
  const [ty, tm, td] = today.split('-').map(Number)
  const [ny, nm, nd] = then.split('-').map(Number)
  // 用 UTC 零点做日期差，避免浏览器本地时区或夏令时影响分组。
  return Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(ny, nm - 1, nd)) / 86400000)
}

/**
 * 返回非空分组数组：`[{ key, label, items }]`。
 * `sessions` 的顺序由后端给出（置顶、更新时间倒序），这里只做分组不重排。
 */
export function groupSessions(sessions, now = new Date()) {
  const buckets = {
    pinned: [],
    today: [],
    yesterday: [],
    week: [],
    earlier: [],
  }
  for (const session of sessions || []) {
    if (session.pinned) {
      buckets.pinned.push(session)
      continue
    }
    const days = daysAgo(session.updated_at || session.created_at, now)
    if (days <= 0) buckets.today.push(session)
    else if (days === 1) buckets.yesterday.push(session)
    else if (days <= 7) buckets.week.push(session)
    else buckets.earlier.push(session)
  }
  return [
    { key: 'pinned', label: '置顶', items: buckets.pinned },
    { key: 'today', label: '今天', items: buckets.today },
    { key: 'yesterday', label: '昨天', items: buckets.yesterday },
    { key: 'week', label: '7天内', items: buckets.week },
    { key: 'earlier', label: '更早', items: buckets.earlier },
  ].filter((group) => group.items.length)
}
