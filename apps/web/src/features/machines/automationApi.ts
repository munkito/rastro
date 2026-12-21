/** Cliente de triggers y programaciones del grafo (docs/api/F5.md §4 y §5). */
import { api } from '@/lib/api'

export type ConfirmReason = 'api_key' | 'personal_data'

export interface TriggerDecl {
  when: string
  run: string
  limit: number | null
}

export interface GraphTrigger {
  machine_ref: string
  display_name: string
  enabled: boolean
  enabled_by: { id: string; username: string | null } | null
  confirmed: boolean
  disabled_reason: 'access_lost' | 'machine_missing' | null
  cursor_seq?: number
  updated_at?: string | null
  triggers: TriggerDecl[]
  /** Huella de la definición que el servidor tiene ahora; se manda al activar (409 `machine_changed` si cambió). */
  definition_sha256?: string | null
  /** El administrador (o el despliegue) tiene los triggers apagados: se guarda, pero no dispara. */
  globally_disabled?: boolean
}

const enc = encodeURIComponent

export const triggersKey = (graphId: string) => ['graph-triggers', graphId] as const
export const listTriggers = (graphId: string) => api<GraphTrigger[]>(`/graphs/${enc(graphId)}/triggers`)
export const setTrigger = (graphId: string, ref: string, body: { enabled: boolean; confirm: boolean; disclaimers_accepted?: boolean; definition_sha256?: string }) =>
  api<GraphTrigger>(`/graphs/${enc(graphId)}/triggers/${enc(ref)}`, { method: 'PUT', body })

export type StoppedReason = 'legal_basis' | 'access_lost' | 'input_missing' | 'machine_missing' | 'machine_unavailable'

export interface Schedule {
  id: string
  graph_id: string
  machine_ref: string
  display_name: string
  cron: string
  tz: string
  entity_ids: string[]
  enabled: boolean
  confirmed: boolean
  webhook_id: string | null
  next_run_at: string | null
  next_runs: string[]
  last_run_id: string | null
  retry_until: string | null
  stopped_reason: StoppedReason | null
  created_by: { id: string; username: string | null }
  created_at: string
  updated_at: string
}

export interface ScheduleBody {
  machine_ref: string
  cron: string
  tz: string
  entity_ids: string[]
  enabled: boolean
  confirm: boolean
  webhook_id: string | null
  disclaimers_accepted: boolean
  /** Huella de la versión revisada (`definition_sha256` del detalle): si cambió, 409 `machine_changed`. */
  definition_sha256?: string
}

export const schedulesKey = (graphId: string) => ['graph-schedules', graphId] as const
export const listSchedules = (graphId: string) => api<Schedule[]>(`/graphs/${enc(graphId)}/schedules`)
export const createSchedule = (graphId: string, body: ScheduleBody) =>
  api<Schedule>(`/graphs/${enc(graphId)}/schedules`, { method: 'POST', body })
export const patchSchedule = (id: string, body: Partial<Omit<ScheduleBody, 'machine_ref'>>) =>
  api<Schedule>(`/schedules/${enc(id)}`, { method: 'PATCH', body })
export const deleteSchedule = (id: string) => api(`/schedules/${enc(id)}`, { method: 'DELETE' })

/** Webhooks entre los que elegir al crear una programación (solo los lista un administrador: `GET /api/admin/webhooks`). */
export interface WebhookChoice {
  id: string
  name: string
  enabled: boolean
}
export const listWebhookChoices = () => api<WebhookChoice[]>('/admin/webhooks')
