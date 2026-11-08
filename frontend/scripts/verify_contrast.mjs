// 对比度守卫：把 style.css 注释里「≥4.5:1」的承诺变成可执行检查。
// 之前调色只能靠肉眼，语义色小字（success / warning）实测只有 4.5x:1，
// 几乎没有余量，任何一次调色都可能静默掉到阈值以下。
// 同时检查亮色 --color-* 令牌在暗色块里都有对应值，防止「只改亮色」的漏改。
import fs from 'node:fs'
import path from 'node:path'

const root = path.resolve(import.meta.dirname, '..')
const css = fs.readFileSync(path.join(root, 'src/style.css'), 'utf8')

/** 取出一个顶层规则块的内容（令牌块是扁平的，但注释里可能有花括号，逐字符配平）。 */
function blockOf(selector) {
  const start = css.indexOf(selector)
  if (start < 0) throw new Error(`找不到选择器 ${selector}`)
  const open = css.indexOf('{', start)
  if (open < 0) throw new Error(`${selector} 没有规则块`)
  let depth = 0
  for (let i = open; i < css.length; i += 1) {
    if (css[i] === '{') depth += 1
    else if (css[i] === '}') {
      depth -= 1
      if (depth === 0) return css.slice(open + 1, i)
    }
  }
  throw new Error(`${selector} 规则块没有闭合`)
}

function tokensOf(selector) {
  const out = new Map()
  for (const match of blockOf(selector).matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    out.set(match[1], match[2].trim())
  }
  return out
}

const light = tokensOf(':root {')
const dark = tokensOf(":root[data-theme='dark'] {")

/** #rgb / #rrggbb -> 线性亮度；只处理守卫里用到的纯色值。 */
function luminance(value) {
  const hex = value.trim().replace('#', '')
  if (!/^[0-9a-f]{3}$|^[0-9a-f]{6}$/i.test(hex)) return null
  const full = hex.length === 3 ? [...hex].map((c) => c + c).join('') : hex
  const channels = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255)
  const [r, g, b] = channels.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(fg, bg) {
  const a = luminance(fg)
  const b = luminance(bg)
  if (a === null || b === null) return null
  const hi = Math.max(a, b)
  const lo = Math.min(a, b)
  return (hi + 0.05) / (lo + 0.05)
}

// [前景, 背景, 最低比值, 说明]：全部是承载信息的文字/控件，按 WCAG AA 4.5:1 检查。
const PAIRS = [
  ['--color-text', '--color-bg', 4.5, '正文 / 页面底'],
  ['--color-text', '--color-surface', 4.5, '正文 / 白卡片'],
  ['--color-text-secondary', '--color-surface', 4.5, '次要文字 / 白卡片'],
  ['--color-text-muted', '--color-bg', 4.5, '弱化文字 / 页面底'],
  ['--color-text-muted', '--color-surface', 4.5, '弱化文字 / 白卡片'],
  ['--color-on-primary', '--color-primary-strong', 4.5, '主按钮文字 / 主色填充'],
  ['--color-success-text', '--color-success-bg', 4.5, '成功徽章'],
  ['--color-warning-text', '--color-warning-bg', 4.5, '警告徽章'],
  ['--color-error-text', '--color-error-bg', 4.5, '错误徽章'],
  ['--color-info-text', '--color-info-bg', 4.5, '信息徽章'],
  ['--color-nav-text-muted', '--color-nav-bg', 4.5, '导航次要文字'],
  ['--dh-ink', '--dh-paper', 4.5, 'DH 正文 / 暖纸'],
  ['--dh-ink-soft', '--dh-paper', 4.5, 'DH 次要文字 / 暖纸'],
  ['--dh-text-muted', '--dh-hero', 4.5, 'DH 深底次要文字'],
]

// 禁用态与纯装饰按 WCAG 豁免 4.5:1；这里只记录基线，防止后续调色继续变淡。
// DH 金色只用于装饰线/大字，信息性小字必须改用 --dh-ink-soft。
const EXEMPT = [
  ['--color-text-faint', '--color-surface', '禁用态 / 装饰'],
  ['--dh-gold', '--dh-surface', 'DH 金色装饰'],
]

const failures = []
const rows = []
const notes = []

for (const [theme, tokens] of [
  ['亮色', light],
  ['暗色', dark],
]) {
  for (const [fg, bg, min, label] of PAIRS) {
    const ratio = contrast(tokens.get(fg) ?? '', tokens.get(bg) ?? '')
    if (ratio === null) {
      failures.push(`${theme} ${label}: 令牌缺失或非纯色（${fg} / ${bg}）`)
      continue
    }
    rows.push(`${theme} ${label}: ${ratio.toFixed(2)}:1 (min ${min})`)
    if (ratio < min) failures.push(`${theme} ${label}: ${ratio.toFixed(2)}:1 < ${min}:1`)
  }
}

for (const [theme, tokens] of [
  ['亮色', light],
  ['暗色', dark],
]) {
  for (const [fg, bg, label] of EXEMPT) {
    const ratio = contrast(tokens.get(fg) ?? '', tokens.get(bg) ?? '')
    notes.push(`${theme} ${label}: ${ratio === null ? 'n/a' : `${ratio.toFixed(2)}:1`}（豁免）`)
  }
}

// 亮色 --color-* 必须在暗色块里有对应定义；尺寸/动效/阴影令牌不随主题，不在此列。
// DH 语义色明暗同值是有意的设计选择（独立暖纸子主题），只列清单不判失败。
for (const name of light.keys()) {
  if (!name.startsWith('--color-')) continue
  if (!dark.has(name)) failures.push(`暗色主题缺少令牌定义：${name}`)
}
const sameValue = [...light.keys()].filter(
  (name) => name.startsWith('--color-') && dark.has(name) && dark.get(name) === light.get(name),
)

// UX-01 守卫：DH 页面的暖纸/朱砂/金色 rgba 字面量已收敛为令牌或 color-mix，
// 这里写死清单防止回潮。刻意不做通用解析：纯黑/白覆盖与「有意保留，不随主题」
// 的阴影墨色（rgb(0 0 0 …)、rgb(36 31 25 …)）是注释声明过的装饰字面值，不在禁用列。
// 同一批字面量的逗号形式（rgb(R, …) / rgba(R, …)）一并禁用（V2-15），防止换个
// 写法绕过检查；前缀按各清单字面量的 R 通道构造，合法保留项的 R 值（0 / 36）
// 不在任何禁用清单里，现状的 rgba(0, 0, 0 …) 阴影与 rgba(36, 31, 25 …) 墨色阴影不受影响。
const rgbBans = [
  [
    'src/views/SpecialCollectionView.vue',
    ['247 241 229', '181 72 58', '164 123 69', '201 168 106', '255 255 255'],
  ],
  [
    'src/components/special/ItemDetailDrawer.vue',
    ['247 241 229', '181 72 58', '164 123 69', '201 168 106', '255 255 255'],
  ],
  // 学人档案页：门厅的 rgb(181 72 58 / 30%) 朱砂辉光是有意保留的冻结装饰色
  // （与 --dh-accent-glow 同基色、档位 30% ≠ 32%，且不能从随主题变化的
  // --dh-accent-soft 派生），因此 181 72 58 不列进本页的禁用清单。
  ['src/views/ScholarProfileView.vue', ['247 241 229', '164 123 69']],
  ['src/views/ExhibitionView.vue', ['247 241 229']],
]
for (const [file, bannedRgbLiterals] of rgbBans) {
  const text = fs.readFileSync(path.join(root, file), 'utf8')
  for (const literal of bannedRgbLiterals) {
    if (text.includes(literal)) {
      failures.push(`${file}: 出现应替换为 DH 派生令牌的 RGB 字面量（rgb(${literal} …)）`)
    }
    const r = literal.split(' ')[0]
    for (const prefix of [`rgb(${r},`, `rgba(${r},`]) {
      if (text.includes(prefix)) {
        failures.push(`${file}: 出现应替换为 DH 派生令牌的 RGB 字面量（${prefix} …，逗号形式）`)
      }
    }
  }
}

if (failures.length) {
  console.error('[XX] 对比度与主题令牌')
  for (const failure of failures) console.error(`  - ${failure}`)
  process.exit(1)
}

console.log(`[OK] 对比度 ${rows.length} 组全部达标（亮/暗两套 + DH），${EXEMPT.length * 2} 组豁免项已记录`)
console.log(
  `[OK] 暗色主题覆盖 ${[...light.keys()].filter((k) => k.startsWith('--color-')).length} 个 --color-* 令牌`,
)
console.log(
  `[i] 明暗同值令牌 ${sameValue.length} 个（有意保留，改动前先做视觉走查）：${sameValue.join(', ') || '无'}`,
)
if (notes.length) console.log(`[i] ${notes.join(' | ')}`)
