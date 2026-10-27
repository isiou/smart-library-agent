/**
 * SSR 渲染守卫专用的 Pinia 安装器。
 *
 * Vite 8 会为 SSR 预打包依赖：在守卫脚本里直接 `import { createPinia } from 'pinia'`
 * 拿到的是 Node 的一份实例，而组件与 store 用的是预打包后的另一份。两份实例各有
 * 自己的 `activePinia`，于是 `setActivePinia()` 影响不到组件，渲染直接抛
 * `getActivePinia() was called but there was no active Pinia`。
 *
 * 本模块经 `server.ssrLoadModule()` 加载，与组件共享同一份 Pinia 实例。
 */
import { createPinia, setActivePinia } from 'pinia'

export function installPinia(app) {
  const pinia = createPinia()
  setActivePinia(pinia)
  app.use(pinia)
  return pinia
}
