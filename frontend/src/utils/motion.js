/**
 * 系统「减少动态效果」偏好。
 *
 * 页面里的 CSS 动效由 style.css 的全站兜底统一关闭；JS 侧的 rAF 动效读这里，
 * 用于跳过插值/装饰性动画（但保留功能必需的渲染与拾取）。SSR 或没有 matchMedia
 * 的环境按「允许动效」回退，避免服务端渲染与老浏览器抛错。
 */
export function prefersReducedMotion() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** 装饰性动效时长：偏好减少动态效果时归零，否则原样返回给定毫秒数。 */
export function motionDuration(ms) {
  return prefersReducedMotion() ? 0 : ms
}

/** 按系统「减少动态效果」偏好返回滚动行为。 */
export function scrollBehavior() {
  return prefersReducedMotion() ? 'auto' : 'smooth'
}
