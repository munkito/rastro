/** Textos `agents.*`: van con el código de los agentes, que no pesa en el bundle inicial. */
import i18n from '@/i18n'
import en from '@/i18n/agents/en.json'
import es from '@/i18n/agents/es.json'

i18n.addResourceBundle('es', 'translation', { agents: es }, true, false)
i18n.addResourceBundle('en', 'translation', { agents: en }, true, false)
