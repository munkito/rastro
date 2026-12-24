/** Avisos en la aplicación (docs/api/F5.md §6.1). */
import { api } from '@/lib/api'

export type NotificationKind =
  | 'schedule_diff'
  | 'schedule_skipped'
  | 'schedule_stopped'
  | 'prompt_pending'
  | 'trigger_throttled'
  | 'trigger_disabled'
  | 'trigger_skipped'
  | 'machine_failed'
  | 'schedule_machine_changed'
  | 'trigger_machine_changed'
  | 'agent_request'
  | 'retention_warning'

/** Solo ids, recuentos y enlaces: nunca valores de entidades. `case_id` (si llega) permite enlazar al grafo. */
export interface NotificationPayload {
  graph_id?: string
  case_id?: string
  machine_run_id?: string
  schedule_id?: string
  machine_ref?: string
  counts?: { new?: number; gone?: number; produced?: number; skipped?: number }
  limit?: number
  skipped_ops?: number
  reason?: string
  /** Código del error de una machine fallida (`machines.error.<code>`). */
  code?: string
  /** `agent_request` (docs/api/F7.md §2.3): nunca valores de entidades ni el motivo del agente. */
  request_id?: string
  kind?: 'transform' | 'machine'
  transform_id?: string
  /** Nombre del transform o de la machine; no hay nombre de grafo (F7.md §2.3). */
  transform_name?: string
  entity_count?: number
  token_name?: string
  expires_at?: string
  /** `retention_warning` (F8-02): días que quedan y fechas en ISO; nunca el nombre del caso. */
  days_left?: number
  retention_until?: string
  purge_on?: string
}

export interface AppNotification {
  id: string
  kind: NotificationKind | string
  payload: NotificationPayload
  created_at: string
  read_at: string | null
}

export interface NotificationList {
  items: AppNotification[]
  unread: number
}

export const NOTIFICATIONS_KEY = ['notifications'] as const
/** Cada cuánto se pregunta por avisos nuevos (F5-20). */
export const POLL_MS = 60_000

export const listNotifications = (limit = 30) => api<NotificationList>('/notifications', { query: { limit } })
export const markRead = (id: string) => api(`/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' })
export const markAllRead = () => api('/notifications/read-all', { method: 'POST' })
