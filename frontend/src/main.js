/** 应用入口：挂载 Vue 实例、Pinia、路由与全局样式。 */
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { reportFatalError } from './utils/appError'
import './style.css'

const app = createApp(App)
app.config.errorHandler = (error, instance, info) => {
  console.error('Unhandled Vue error:', error, info)
  reportFatalError('页面发生错误，请刷新后重试。')
}
app.use(createPinia())
app.use(router)
app.mount('#app')
