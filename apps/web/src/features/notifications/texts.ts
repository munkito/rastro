/** Textos `notifications.*`: van con el trozo de la campana, que se pide en diferido (F5-23). */
import i18n from '@/i18n'
import en from '@/i18n/notifications/en.json'
import es from '@/i18n/notifications/es.json'

i18n.addResourceBundle('es', 'translation', { notifications: es }, true, false)
i18n.addResourceBundle('en', 'translation', { notifications: en }, true, false)
