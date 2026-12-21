/**
 * Textos `automation.*` (triggers, programaciones y administración de la automatización), salvo `automation.nav`,
 * que usa la barra superior. Van en su propio fichero y se registran al cargar el código que los usa, que vive en
 * trozos bajo demanda: no pesan en el bundle inicial (F5-23). Todo componente que use `t('automation…')` lo importa.
 */
import i18n from '@/i18n'
import en from '@/i18n/automation/en.json'
import es from '@/i18n/automation/es.json'

i18n.addResourceBundle('es', 'translation', { automation: es }, true, false)
i18n.addResourceBundle('en', 'translation', { automation: en }, true, false)
