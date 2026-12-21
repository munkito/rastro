/**
 * Textos `machines.*` (salvo `machines.nav`, que usa la barra superior). Van en su propio fichero y se registran
 * al cargar el código de machines, que vive en trozos bajo demanda: así no pesan en el bundle inicial (F5-23).
 * Todo componente de machines que use `t('machines…')` importa este módulo.
 */
import i18n from '@/i18n'
import en from '@/i18n/machines/en.json'
import es from '@/i18n/machines/es.json'

i18n.addResourceBundle('es', 'translation', { machines: es }, true, false)
i18n.addResourceBundle('en', 'translation', { machines: en }, true, false)
