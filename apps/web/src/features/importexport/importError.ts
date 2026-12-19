import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { infoOf } from './api'

/** Texto claro para un fallo de subida, vista previa o inicio de una importación. */
export function importErrorText(t: TFunction, e: unknown): string {
  if (!(e instanceof ApiError)) return errorText(t, e)
  const info = infoOf(e)
  switch (e.status) {
    case 403:
      return t('importexport.import.e403')
    case 409:
      // `info` es el id de la importación en marcha: no sirve de texto
      return e.code === 'import_running' ? t('importexport.import.e409') : (info ?? errorText(t, e))
    case 413:
      return t('importexport.import.e413')
    case 415:
      return t('importexport.import.e415')
    case 422:
      return info ? `${t('importexport.import.e422')} ${info}` : t('importexport.import.e422')
    default:
      return errorText(t, e)
  }
}

/** Texto claro para un fallo al exportar. */
export function exportErrorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 403) return t('importexport.export.e403')
    if (e.status === 503) return t('importexport.export.e503')
  }
  return errorText(t, e)
}
