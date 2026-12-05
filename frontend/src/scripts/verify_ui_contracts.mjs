// 导航、图标与 CSS 令牌契约守卫，这些关系没有编译期检查，路径写错只会落到 /chat，图标名写错不会渲染，CSS 变量写错会静默变空 这里在构建前做一次静态对照
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

import { beijingDateKey, formatDate, formatDateTime } from '../src/utils/format.js'
import { isQueryOnlyChange } from '../src/utils/navigation.js'

const root = path.resolve(import.meta.dirname, '..')
const src = path.join(root, 'src')
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8')

const sidebar = read('src/components/layout/SideBar.vue')
const router = read('src/router/index.js')
const iconSource = read('src/components/common/AppIcon.vue')

const navStart = sidebar.indexOf('const NAV_GROUPS')
const navEnd = sidebar.indexOf('\nfunction canSee', navStart)
const navSource = navStart >= 0 && navEnd > navStart ? sidebar.slice(navStart, navEnd) : ''
const navItems = [
  ...navSource.matchAll(/\{[^}]*path:\s*'([^']+)'[^}]*name:\s*'([^']+)'[^}]*icon:\s*'([^']+)'[^}]*\}/g),
].map((match) => ({ path: match[1], name: match[2], icon: match[3] }))

const routePaths = new Set([...router.matchAll(/\bpath:\s*'([^']+)'/g)].map((match) => match[1]))
const routeNames = new Set([...router.matchAll(/\bname:\s*'([^']+)'/g)].map((match) => match[1]))

const bodyStart = iconSource.indexOf('const ICON_BODIES')
const bodyEnd = iconSource.indexOf('const ICON_EXTRAS', bodyStart)
const iconSourceBlock = bodyStart >= 0 && bodyEnd > bodyStart ? iconSource.slice(bodyStart, bodyEnd) : ''
const iconNames = new Set(
  [...iconSourceBlock.matchAll(/^\s{2}(?:'([^']+)'|([a-z0-9-]+)):/gm)].map((match) => match[1] || match[2]),
)

const failures = []
if (!navItems.length) failures.push('无法从 SideBar.vue 解析导航项')
for (const item of navItems) {
  if (!routePaths.has(item.path)) failures.push(`导航路径没有对应路由：${item.path}`)
  if (!routeNames.has(item.name)) failures.push(`导航 name 没有对应路由：${item.name}`)
  if (!iconNames.has(item.icon)) failures.push(`导航图标未在 AppIcon 注册：${item.icon}`)
}
const icons = navItems.map((item) => item.icon)
const duplicateIcons = icons.filter((icon, index) => icons.indexOf(icon) !== index)
if (duplicateIcons.length) failures.push(`导航图标重复：${[...new Set(duplicateIcons)].join(', ')}`)

// 游客态主题按钮在侧栏左端，菜单必须左对齐；右对齐会把 132px 宽的浮层推出视口
if (!sidebar.includes('sidebar-account--guest')) {
  failures.push('游客态账户行缺少 sidebar-account--guest 类')
}
if (!/\.sidebar-account--guest[^{]*\.theme-menu[^{]*\{[^}]*left:\s*0/.test(sidebar)) {
  failures.push('游客态主题菜单缺少左对齐规则')
}

const definitions = new Set()
const used = []
/**
 * walk信息
 *
 * @param dir 参数值
 */
function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      walk(full)
    } else if (/\.(vue|js|css)$/.test(entry.name)) {
      const text = fs.readFileSync(full, 'utf8')
      for (const match of text.matchAll(/(--[a-z0-9-]+)\s*:/gi)) definitions.add(match[1])
      // Vue/Svelte 内联 style 对象会写成 '--token': value
      for (const match of text.matchAll(/(['\"])(--[a-z0-9-]+)\1\s*:/gi)) definitions.add(match[2])
      for (const match of text.matchAll(/var\(\s*(--[a-z0-9-]+)/gi)) {
        used.push({ token: match[1], file: path.relative(root, full) })
      }
    }
  }
}
walk(src)
const undefinedTokens = used.filter((item) => !definitions.has(item.token))
if (undefinedTokens.length) {
  const sample = [...new Set(undefinedTokens.map((item) => `${item.token} (${item.file})`))].slice(0, 10)
  failures.push(`存在未定义的 CSS 变量：${sample.join(', ')}`)
}

if (failures.length) {
  console.error('[XX] UI contracts')
  for (const failure of failures) console.error(`  - ${failure}`)
  process.exit(1)
}
// 同页只改查询串（图谱聚焦、筛选、分页）时保持视口；路径变化与锚点才回到页首
assert.equal(
  isQueryOnlyChange({ path: '/special', query: { subject: '陈嘉庚' } }, { path: '/special', query: {} }),
  true,
)
assert.equal(isQueryOnlyChange({ path: '/books', query: { q: '三体' } }, { path: '/chat' }), false)
assert.equal(isQueryOnlyChange({ path: '/special', hash: '#graph' }, { path: '/special' }), false)
assert.equal(isQueryOnlyChange({ path: '/chat' }, {}), false)

// 时间统一为北京时间，带时区值必须按 Asia/Shanghai 展示而不能跟随运行机器的时区
assert.equal(beijingDateKey('2026-01-01T16:30:00Z'), '2026-01-02')
assert.equal(formatDate('2026-01-01T00:00:00Z'), '2026-01-01')
assert.equal(formatDate('2026-01-01T16:30:00Z'), '2026-01-02')
assert.equal(formatDateTime('2026-01-01T16:30:00Z'), '2026-01-02 00:30')
assert.equal(formatDateTime('2026-01-01T00:30:00+08:00'), '2026-01-01 00:30')
// 无时区值按北京时间墙钟原样展示
assert.equal(formatDate('2026-01-01T00:00:00'), '2026-01-01')
assert.equal(formatDateTime('2026-01-01T00:30:00'), '2026-01-01 00:30')

console.log(`[OK] 导航 ${navItems.length} 项、图标 ${icons.length} 个、CSS 变量 ${definitions.size} 个`)
console.log('[OK] 同页查询串变化保持视口')
console.log('[OK] 时间格式固定 Asia/Shanghai')
