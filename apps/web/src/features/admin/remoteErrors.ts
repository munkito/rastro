import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'

/** Cuerpo `{detail, info}` de un error de la API (`info` puede ser texto o lista). */
export function errorInfo(e: unknown): { detail: string; info: string[]; data: Record<string, unknown> } {
  const data = e instanceof ApiError && typeof e.data === 'object' && e.data !== null ? (e.data as Record<string, unknown>) : {}
  const raw = data.info
  const info = Array.isArray(raw) ? raw.filter((x): x is string => typeof x === 'string') : typeof raw === 'string' && raw ? [raw] : []
  return { detail: e instanceof ApiError ? e.code : '', info, data }
}

const KNOWN = new Set([
  'name_taken',
  'manifest_rejected',
  'trx_no_manifest',
  'not_trx',
  'transforms_invalid',
  'package_in_use',
  'package_builtin',
  'package_exists',
  'package_id_reserved',
  'server_name_taken',
  'signature_required',
  'signature_invalid',
  'package_too_large',
  'signature_too_large',
  'catalog_changed',
])

/** Texto de un error de los servidores remotos o los paquetes; lo demás cae en `errorText`. */
export function remoteErrorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError && KNOWN.has(e.code)) return t(`remote.errors.${e.code}`)
  if (e instanceof ApiError && e.status === 413) return t('remote.errors.package_too_large')
  if (e instanceof ApiError && e.status === 422 && e.code !== 'validation' && e.code !== 'unknown') return t('remote.errors.rejected', { code: e.code })
  return errorText(t, e)
}
