import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import './style.css'
import 'highlight.js/styles/atom-one-dark.css'

const app = createApp(App)
app.config.errorHandler = (err, instance, info) => {
  console.error('[Global error]', err, info)
}
app.use(createPinia())
app.use(router)
app.mount('#app')
