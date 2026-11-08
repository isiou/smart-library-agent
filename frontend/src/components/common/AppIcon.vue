<script setup>
/**
 * 图标集：名称到图形的单一映射表。
 *
 * 名字不存在就什么都不渲染 —— 页面不报错，只是那块空白。所以新增图标名必须
 * 同时在这里加一条映射，否则写的人只会看到「没画出来」。`ALIASES` 只覆盖
 * 几个历史改名，不是通用的别名保护；开发期对未实现的名字打 console.warn，
 * 生产环境行为不变（仍然什么都不渲染）。
 *
 * 图标默认是装饰性的（`decorative` 默认 true，输出 `aria-hidden="true"`）：
 * 图形本身不向读屏传义，可访问名称必须来自所在按钮的 aria-label 或相邻文字。
 * 全量审计（2026-11-07）确认所有调用点均满足该前提；若某天图标单独承载信息，
 * 传 `decorative: false` 并自行提供可访问名称。
 */
import { computed } from 'vue'

const props = defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 20 },
  /** 默认按装饰处理并输出 aria-hidden；图标独立承载信息时显式传 false。 */
  decorative: { type: Boolean, default: true },
})

// 少数几个调用点用的是别的名字，指向同一个图形。仅此而已。
const ALIASES = {
  'trash-2': 'trash2',
  link: 'file-text',
  upload: 'upload-cloud',
}

// 图标主体：每个名字一条 SVG 子元素。表驱动让「名称清单」与「图形」天然同源，
// 不会再出现 v-if 链与 ICON_NAMES 两份手工清单漂移的问题。
const ICON_BODIES = {
  building:
    '<path d="M3 21h18" /> <path d="M4 21V10l6-4 4 2 6-4v15" /> <path d="M9 21v-4a3 3 0 0 1 6 0v4" /> <rect x="7" y="12" width="2" height="3" rx="0.3" /> <rect x="11" y="10" width="2" height="5" rx="0.3" /> <rect x="15" y="12" width="2" height="3" rx="0.3" />',
  'message-circle':
    '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />',
  'book-open':
    '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /> <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />',
  search: '<circle cx="11" cy="11" r="8" /> <path d="m21 21-4.35-4.35" />',
  'clipboard-list':
    '<rect x="8" y="2" width="8" height="4" rx="1" /> <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" /> <path d="M9 14h6" /> <path d="M9 10h6" /> <path d="M9 18h6" />',
  'bar-chart': '<path d="M18 20V10" /> <path d="M12 20V4" /> <path d="M6 20v-6" />',
  'file-text':
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /> <polyline points="14 2 14 8 20 8" /> <path d="M10 13h4" /> <path d="M8 17h8" /> <path d="M8 9h2" />',
  image:
    '<rect x="3" y="3" width="18" height="18" rx="2" /> <circle cx="8.5" cy="8.5" r="1.5" /> <path d="m21 15-5-5L5 21" />',
  'upload-cloud':
    '<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" /> <polyline points="12 13 12 23" /> <path d="m9 16 3-3 3 3" />',
  user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /> <circle cx="12" cy="7" r="4" />',
  bot: '<rect x="3" y="7" width="18" height="13" rx="2" /> <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /> <path d="M12 12h.01" /> <path d="M9 16h6" /> <circle cx="9" cy="12" r="1" fill="currentColor" stroke="none" /> <circle cx="15" cy="12" r="1" fill="currentColor" stroke="none" />',
  trash2:
    '<path d="M3 6h18" /> <path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" /> <path d="M19 6l-.867 12.142A2 2 0 0 1 16.138 20H7.862a2 2 0 0 1-1.995-1.858L5 6" /> <path d="M10 11v5" /> <path d="M14 11v5" />',
  x: '<path d="M18 6 6 18" /> <path d="m6 6 12 12" />',
  send: '<path d="m22 2-7 20-4-9-9-4Z" /> <path d="M22 2 11 13" />',
  loader: '<path d="M21 12a9 9 0 1 1-6.219-8.56" />',
  clock: '<circle cx="12" cy="12" r="10" /> <polyline points="12 6 12 12 16 14" />',
  'check-circle':
    '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" /> <polyline points="22 4 12 14.01 9 11.01" />',
  'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z" /> <circle cx="12" cy="10" r="3" />',
  plus: '<path d="M5 12h14" /> <path d="M12 5v14" />',
  'refresh-cw': '<path d="M21 12a9 9 0 1 1-2.64-6.36" /> <path d="M21 3v6h-6" />',
  newspaper:
    '<path d="M4 5h13v15H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z" /> <path d="M17 8h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-3" /> <path d="M7 9h6" /> <path d="M7 13h6" /> <path d="M7 17h4" />',
  calendar:
    '<rect x="3" y="5" width="18" height="16" rx="2" /> <path d="M3 10h18" /> <path d="M8 3v4" /> <path d="M16 3v4" /> <rect x="7" y="13" width="3" height="3" rx="0.5" /> <rect x="14" y="13" width="3" height="3" rx="0.5" />',
  'zoom-in':
    '<circle cx="11" cy="11" r="7" /> <path d="M20 20l-3.5-3.5" /> <path d="M11 8v6" /> <path d="M8 11h6" />',
  'zoom-out': '<circle cx="11" cy="11" r="7" /> <path d="M20 20l-3.5-3.5" /> <path d="M8 11h6" />',
  maximize: '<path d="M4 9V4h5" /> <path d="M20 9V4h-5" /> <path d="M4 15v5h5" /> <path d="M20 15v5h-5" />',
  'arrow-left': '<path d="M19 12H5" /> <path d="M11 18l-6-6 6-6" />',
  'arrow-right': '<path d="M5 12h14" /> <path d="M13 6l6 6-6 6" />',
  'external-link':
    '<path d="M15 3h6v6" /> <path d="M10 14 21 3" /> <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />',
  target:
    '<circle cx="12" cy="12" r="8" /> <circle cx="12" cy="12" r="3.2" /> <path d="M12 2v3" /> <path d="M12 19v3" /> <path d="M2 12h3" /> <path d="M19 12h3" />',
  info: '<circle cx="12" cy="12" r="9" /> <path d="M12 11v5" /> <path d="M12 7.6h.01" />',
  'alert-circle': '<circle cx="12" cy="12" r="9" /> <path d="M12 7.5v5" /> <path d="M12 16.2h.01" />',
  eye: '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6Z" /> <circle cx="12" cy="12" r="3" />',
  pencil: '<path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z" />',
  'eye-off':
    '<path d="m3 3 18 18" /> <path d="M10.6 6.2c.5-.1.9-.2 1.4-.2 6.4 0 10 6 10 6a17.6 17.6 0 0 1-3.1 3.7" /> <path d="M6.7 6.7A17.7 17.7 0 0 0 2 12s3.6 6 10 6a10.9 10.9 0 0 0 4.3-.9" /> <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />',
  mic: '<rect x="9" y="2" width="6" height="11" rx="3" /> <path d="M5 10v1a7 7 0 0 0 14 0v-1" /> <line x1="12" y1="18" x2="12" y2="22" /> <line x1="8" y1="22" x2="16" y2="22" />',
  'volume-2':
    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" /> <path d="M15.54 8.46a5 5 0 0 1 0 7.07" /> <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />',
  stop: '<rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" />',
  // 主题切换三档：跟随系统 / 浅色 / 深色
  monitor:
    '<rect x="2" y="3" width="20" height="14" rx="2" /> <line x1="8" y1="21" x2="16" y2="21" /> <line x1="12" y1="17" x2="12" y2="21" />',
  sun: '<circle cx="12" cy="12" r="5" /> <path d="M12 1v2" /> <path d="M12 21v2" /> <path d="M4.22 4.22l1.42 1.42" /> <path d="M18.36 18.36l1.42 1.42" /> <path d="M1 12h2" /> <path d="M21 12h2" /> <path d="M4.22 19.78l1.42-1.42" /> <path d="M18.36 5.64l1.42-1.42" />',
  moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />',
  // 馆藏布局：三层堆叠的体块，对应四层平面的轴测视角
  layers:
    '<polygon points="12 2 2 7 12 12 22 7 12 2" /> <polyline points="2 17 12 22 22 17" /> <polyline points="2 12 12 17 22 12" />',
  database:
    '<ellipse cx="12" cy="5" rx="9" ry="3" /> <path d="M3 5v14a9 3 0 0 0 18 0V5" /> <path d="M3 12a9 3 0 0 0 18 0" />',
  'log-out':
    '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /> <polyline points="16 17 21 12 16 7" /> <line x1="21" y1="12" x2="9" y2="12" />',
  'chevron-up': '<path d="m18 15-6-6-6 6" />',
  'more-horizontal':
    '<circle cx="5" cy="12" r="1" fill="currentColor" stroke="none" /> <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" /> <circle cx="19" cy="12" r="1" fill="currentColor" stroke="none" />',
  pin: '<path d="M12 17v5" /> <path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" />',
  check: '<polyline points="20 6 9 17 4 12" />',
}

// 与默认值不同的描边宽度 / 附加类（如加载图标的自转）。
const ICON_EXTRAS = {
  x: { sw: 2 },
  loader: { sw: 2, cls: 'spinner-icon' },
  plus: { sw: 2 },
}

// 同一个名字只提示一次，否则每次重算都会刷屏
const warned = new Set()

const resolved = computed(() => ALIASES[props.name] || props.name)

const body = computed(() => {
  const name = resolved.value
  if (name in ICON_BODIES) return ICON_BODIES[name]
  if (import.meta.env.DEV && !warned.has(name)) {
    warned.add(name)
    console.warn(`[AppIcon] 未实现的图标名：${name}（该图标不会渲染）`)
  }
  return ''
})

const extra = computed(() => ICON_EXTRAS[resolved.value] || {})
</script>

<template>
  <svg
    v-if="body"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="extra.sw || 1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    :aria-hidden="decorative ? 'true' : undefined"
    :class="extra.cls"
    v-html="body"
  ></svg>
</template>

<style scoped>
svg {
  display: inline-block;
  vertical-align: middle;
  flex-shrink: 0;
}

.spinner-icon {
  animation: spin var(--duration-spin) linear infinite;
}
</style>
