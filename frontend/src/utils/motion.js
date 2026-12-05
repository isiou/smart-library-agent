/** 系统「减少动态效果」偏好 */
export function prefersReducedMotion() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** 装饰性动效时长：偏好减少动态效果时归零，否则原样返回给定毫秒数 */
export function motionDuration(ms) {
  return prefersReducedMotion() ? 0 : ms
}

/** 按系统「减少动态效果」偏好返回滚动行为 */
export function scrollBehavior() {
  return prefersReducedMotion() ? 'auto' : 'smooth'
}
