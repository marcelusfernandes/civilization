import { createI18n } from 'vue-i18n'
import en from '../../../locales/en.json'

export const DEFAULT_LOCALE = 'en'

try {
  if (localStorage.getItem('locale') !== DEFAULT_LOCALE) {
    localStorage.setItem('locale', DEFAULT_LOCALE)
  }
} catch {
  // English still works when browser storage is unavailable.
}

export default createI18n({
  legacy: false,
  locale: DEFAULT_LOCALE,
  fallbackLocale: DEFAULT_LOCALE,
  messages: { en }
})
