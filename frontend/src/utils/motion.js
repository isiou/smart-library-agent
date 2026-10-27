/** 按系统「减少动态效果」偏好返回滚动行为。 */
export function scrollBehavior() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'smooth'
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
}
