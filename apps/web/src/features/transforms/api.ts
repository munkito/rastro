import { api } from '@/lib/api'

export const LIMITS = [12, 50, 256, 1000, 10000] as const
export type Limit = (typeof LIMITS)[number]

export interface SettingDecl {
  type: 'string' | 'integer' | 'number' | 'boolean'
  default?: unknown
  description?: string
}

/** Un transform activo (docs/api/F2.md, `GET /api/transforms`). */
export interface TransformInfo {
  id: string
  version: string
  display_name: string
  description: string
  set: string
  source: string
  inputs: string[]
  outputs: string[]
  settings: Record<string, SettingDecl>
  personal_data: boolean
  /** Deja rastro en el objetivo: contacta directamente con él (F6c-03). */
  active: boolean
  /** Viene de un servidor remoto (F6 · E3): `server` es su nombre. */
  remote?: boolean
  server?: string | null
  disclaimer: string | null
  disclaimer_accepted: boolean
  requires_api_key: string | null
  /** Fuente de una clave opcional: sin ella el transform funciona con menos (F6b-2). */
  optional_api_key?: string | null
  /** El usuario tiene la clave de `requires_api_key` u `optional_api_key`, suya o de la organización (F6c).
   *  Opcionales en el tipo para no tocar los fixtures: la API los envía siempre. */
  has_api_key?: boolean
  applies_to: string[]
  /** La fuente exige `RASTRO_CONTACT_EMAIL` (F6b-1); `missing` si no está puesto o es inválido. */
  contact_email_required?: boolean
  contact_email_missing?: boolean
  quota: { daily: number | null; monthly: number | null; used: { day: number; month: number } }
}

export type RunStatus = 'queued' | 'running' | 'done' | 'error' | 'cancelled'

export interface JobInfo {
  id: string
  input_entity_id: string
  status: RunStatus
  cached: boolean
  results: number
  error: string | null
  /** `source_quota`: la fuente agotó su cuota (docs/api/F6b-1.md §4). */
  error_code?: string | null
  /** Segundos de espera hasta poder reintentar, o `null` si no se sabe. */
  retry_after?: number | null
}

export interface RunInfo {
  id: string
  graph_id: string
  transform_id: string
  transform_version: string
  status: RunStatus
  limit: number
  total: number
  finished: number
  failed: number
  created_at: string | null
  jobs: JobInfo[]
}

export const listTransforms = (types: string[]) =>
  api<TransformInfo[]>(`/transforms?${types.map((t) => `type=${encodeURIComponent(t)}`).join('&')}`)

export interface StartRun {
  transform_id: string
  entity_ids: string[]
  limit: Limit
  disclaimer_accepted?: boolean
}
export const startRun = (graphId: string, body: StartRun) =>
  api<RunInfo>(`/graphs/${graphId}/runs`, { method: 'POST', body })

export const cancelRun = (runId: string) => api<{ status: RunStatus }>(`/runs/${runId}/cancel`, { method: 'POST' })

/** Eventos del WebSocket `/api/ws/runs/{id}`. */
export type RunEvent =
  | { type: 'snapshot'; run: RunInfo }
  | { type: 'job'; job_id: string; status: RunStatus; cached?: boolean; results?: number; error?: string | null; error_code?: string | null; retry_after?: number | null }
  | { type: 'log'; job_id: string; level: 'debug' | 'info' | 'warning' | 'error'; message: string }
  | { type: 'progress'; job_id: string; done: number; total: number }
  | { type: 'ops'; job_id: string; version: number }
  | { type: 'done'; status: RunStatus; finished: number; failed: number }
  | { type: 'cancelled' }
  | { type: 'ping' }

export function runSocketUrl(runId: string, loc: Location = window.location): string {
  return `${loc.protocol === 'https:' ? 'wss' : 'ws'}://${loc.host}/api/ws/runs/${encodeURIComponent(runId)}`
}
