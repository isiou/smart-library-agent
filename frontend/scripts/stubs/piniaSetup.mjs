/** SSR 渲染守卫专用的 Pinia 安装器 */
import { createPinia, setActivePinia } from 'pinia'

/** installPinia信息 */
export function installPinia(app) {
  const pinia = createPinia()
  setActivePinia(pinia)
  app.use(pinia)
  return pinia
}
