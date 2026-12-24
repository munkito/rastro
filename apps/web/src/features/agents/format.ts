import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { safeText } from '@/lib/safeText'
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
  if (code && OWN.has(code)) return t(`agents.error.${code}`)
  // códigos generales de la API (F8): una propuesta que coincide con la purga, o el límite general
  if (code === 'case_purged' || code === 'too_many_requests') return t(`errors.${code}`)
  return t('agents.error.unknown')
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

function rawName(r: AgentRequest): string {
  if (r.transform_name) return r.transform_name
  return r.kind === 'machine' ? (r.machine?.display_name ?? r.machine?.ref ?? '') : (r.transform?.display_name || r.transform?.id || '')
}

/** Nombre de lo que se ejecutará, según sea transform o machine, con los caracteres ocultos escritos (§18). */
export function requestName(r: AgentRequest): string {
  return safeText(rawName(r)).text
}

/** Si el nombre traía caracteres ocultos (para avisarlo junto a él). */
export const requestNameHidden = (r: AgentRequest): boolean => safeText(rawName(r)).hidden

/** Una línea: «DNS sobre 3 entidades» o «Machine X sobre 3 entidades». */
export function requestSummary(t: TFunction, r: AgentRequest): string {
  const count = r.entity_count ?? r.entities?.length ?? 0
  return t(r.kind === 'machine' ? 'agents.requests.summary_machine' : 'agents.requests.summary_transform', { name: requestName(r), count })
}
