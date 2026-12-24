import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'

// códigos generales de la API (F8) que ya explica `errorText`
const GENERAL = new Set(['too_many_requests', 'case_purged'])
const CODES = new Set(['legal_basis_required', 'api_key_missing', 'quota_exceeded', 'not_applicable', 'transform_not_found', 'invalid_limit', 'entity_not_found'])

/** Texto de un rechazo al lanzar (docs/api/F2.md): qué pasó y qué hacer. */
export function runErrorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError && CODES.has(e.code)) {
    const info = String((e.data as { info?: unknown } | undefined)?.info ?? '')
    const [period, limit] = info.split(':')
    return t(`transforms.errors.${e.code}`, { info, period: period === 'month' ? t('transforms.month') : t('transforms.day'), limit })
  }
  if (e instanceof ApiError && GENERAL.has(e.code)) return errorText(t, e)
  if (e instanceof ApiError && e.status === 404) return t('transforms.errors.transform_not_found')
  return t('transforms.errors.generic')
}
