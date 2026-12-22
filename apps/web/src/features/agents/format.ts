import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import type { AgentRequest } from './api'

/** Códigos del contrato (docs/api/F7.md §3 y §2.2) que tienen texto propio. */
const OWN = new Set([
  'scope_not_allowed',
  'invalid_expiry',
  'too_many_tokens',
  'request_not_pending',
  'request_stale',
  'agent_access_disabled',
  'case_closed',
  'token_inactive',
  'forbidden',
  'legal_basis_required',
  'api_key_required',
  'quota_exceeded',
  'too_many_pending_jobs',
  'machine_run_active',
  'rate_limited',
])

/** Texto de un código de error de agentes (también el `error_code` de una solicitud `failed`). */
export function agentCodeText(t: TFunction, code: string | null | undefined): string {
  return code && OWN.has(code) ? t(`agents.error.${code}`) : t('agents.error.unknown')
}

/** Texto claro para un error de la API en esta zona; lo que no es de agentes cae en los errores comunes. */
export function agentErrorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError && OWN.has(e.code)) return t(`agents.error.${e.code}`)
  return errorText(t, e)
}

/** Segundos que faltan para `iso` (nunca negativos). */
export function secondsLeft(iso: string, now: number): number {
  return Math.max(0, Math.ceil((new Date(iso).getTime() - now) / 1000))
}

/** «14:05» (minutos y segundos). */
export function clock(secs: number): string {
  return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`
}

/** Nombre de lo que se ejecutará, según sea transform o machine. */
export function requestName(r: AgentRequest): string {
  if (r.transform_name) return r.transform_name
  return r.kind === 'machine' ? (r.machine?.display_name ?? r.machine?.ref ?? '') : (r.transform?.display_name || r.transform?.id || '')
}

/** Una línea: «DNS sobre 3 entidades» o «Machine X». */
export function requestSummary(t: TFunction, r: AgentRequest): string {
  if (r.kind === 'machine') return t('agents.requests.summary_machine', { name: requestName(r) })
  return t('agents.requests.summary_transform', { name: requestName(r), count: r.entity_count ?? r.entities?.length ?? 0 })
}
