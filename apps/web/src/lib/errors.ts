import type { TFunction } from 'i18next'
import { ApiError } from './api'

const KNOWN = new Set([
  'invalid_credentials',
  'invalid_totp',
  'rate_limited',
  'mfa_required',
  'not_authenticated',
  'csrf',
  'username_taken',
  'last_admin',
  'self_change',
  'last_owner',
  'confirm_mismatch',
  'validation',
  'user_not_found',
  'network',
  'quota_exceeded',
  // F8: límite general de la API (429) y caso purgado por retención (409)
  'too_many_requests',
  'case_purged',
])

/** Texto claro para un error de la API; los códigos desconocidos caen en uno genérico. */
export function errorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError) {
    if (KNOWN.has(e.code)) return t(`errors.${e.code}`)
    if (e.status === 403) return t('errors.forbidden')
    if (e.status === 404) return t('errors.not_found')
  }
  return t('errors.unknown')
}
