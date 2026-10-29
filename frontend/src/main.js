/** 应用入口：挂载 Vue 实例、Pinia、路由与全局样式。 */
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import './style.css'

const app = createApp(App)
app.config.errorHandler = (error, instance, info) => {
  // 局部组件错误由 AppLayout 的 errorCaptured 兜底；这里只记录，
  // 不能把整站替换成致命页（会销毁侧栏、当前路由与进行中的 SSE）。
  console.error('Unhandled Vue error:', error, info)
}
app.use(createPinia())
app.use(router)
app.mount('#app')
