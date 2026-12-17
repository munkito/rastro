import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import en from './en.json'
import es from './es.json'

export const LOCALES = ['es', 'en'] as const
export type Locale = (typeof LOCALES)[number]
const KEY = 'rastro_locale'

function initial(): Locale {
  try {
    const saved = localStorage.getItem(KEY)
    if (saved === 'es' || saved === 'en') return saved
  } catch {
    /* sin almacenamiento */
  }
  return 'es'
}

void i18n.use(initReactI18next).init({
  resources: { es: { translation: es }, en: { translation: en } },
  lng: initial(),
  fallbackLng: 'es',
  interpolation: { escapeValue: false },
})

export function setLocale(l: Locale): void {
  try {
    localStorage.setItem(KEY, l)
  } catch {
    /* sin almacenamiento */
  }
  document.documentElement.lang = l
  void i18n.changeLanguage(l)
}

document.documentElement.lang = i18n.language

export default i18n
