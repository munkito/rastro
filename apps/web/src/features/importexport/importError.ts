import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { ReportFailed } from '../reports/runReport'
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
    if (e.code === 'legal_basis_required') return t('report.e_legal_basis')
    if (e.code === 'too_many_entities') {
      const info = (e.data as { info?: { entities?: number; max?: number } } | undefined)?.info
      return t('report.too_many', { count: info?.entities ?? 0, max: info?.max ?? 2000 })
    }
    if (e.code === 'report_running') return t('report.e_running')
    if (e.code === 'bad_image') return t('report.e_image')
    if (e.status === 403) return t('importexport.export.e403')
    if (e.status === 503) return t('importexport.export.e503')
    if (e.status === 429) return t('importexport.export.e429')
    if (e.code === 'export_too_large') return t('importexport.export.e413')
  }
  // fallos del navegador o del worker que no son de la API
  if (e instanceof Error && e.message === 'svg_too_big') return t('imageexport.svg_too_big_short')
  if (e instanceof Error && e.message === 'no_canvas') return t('imageexport.no_canvas')
  if (e instanceof Error && e.message === 'report_timeout') return t('report.e_timeout')
  if (e instanceof ReportFailed) {
    if (e.message.startsWith('report_too_large')) {
      const max = /(\d+)\s*MiB/.exec(e.message)?.[1]
      return max ? t('report.e_too_large', { max }) : t('report.e_too_large_nomax')
    }
    return e.message || t('report.e_failed')
  }
  return errorText(t, e)
}
