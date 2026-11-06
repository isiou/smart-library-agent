/** 应用入口：挂载 Vue 实例、Pinia、路由与全局样式。 */
import { createApp } from 'vue'
import { createPinia } from 'pinia'
// 字体走 npm 自托管而不是 CDN：图书馆内网与离线部署下 CDN 会静默失败，
// 页面会退回系统字体，字重与字距的整套排版设计随之失效。
// 两个包都只带可变字重，运行时浏览器按 unicode-range 只下载拉丁子集（约 60KB）。
import '@fontsource-variable/inter'
import '@fontsource-variable/jetbrains-mono'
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
