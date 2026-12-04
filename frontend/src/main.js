import { createApp, watchEffect } from 'vue'
import App from './App.vue'
import router from './router'
import i18n from './i18n'

const app = createApp(App)

app.use(router)
app.use(i18n)

watchEffect(() => {
  document.title = i18n.global.t('meta.title')
  document.querySelector('meta[name="description"]').content = i18n.global.t('meta.description')
})

app.mount('#app')
