/** Administración de la automatización (docs/api/F5.md §4.1 y §6.2). Solo `admin`. */
import { api } from '@/lib/api'

export interface MachineSettings {
  triggers_enabled: boolean
  triggers_per_graph_hour: number | null
  schedules_enabled: boolean
  env: { triggers: boolean; schedules: boolean; triggers_per_graph_hour: number }
  effective: { triggers: boolean; schedules: boolean; triggers_per_graph_hour: number }
  updated_by: string | null
  updated_at: string | null
}

export interface SettingsBody {
  triggers_enabled: boolean
  triggers_per_graph_hour: number | null
  schedules_enabled: boolean
}

export const SETTINGS_KEY = ['admin', 'machine-settings'] as const
export const getSettings = () => api<MachineSettings>('/admin/machines/settings')
export const putSettings = (body: SettingsBody) => api<MachineSettings>('/admin/machines/settings', { method: 'PUT', body })

export const MAX_PER_HOUR = 10_000

export interface Webhook {
  id: string
  name: string
  url: string
  enabled: boolean
  last_status: number | null
  last_error: string | null
  last_at: string | null
  created_at: string
}

/** Respuesta de crear: el webhook con su secreto, que no se vuelve a mostrar. */
export type CreatedWebhook = Webhook & { secret: string }

export const WEBHOOKS_KEY = ['admin', 'webhooks'] as const
const enc = encodeURIComponent
export const listWebhooks = () => api<Webhook[]>('/admin/webhooks')
export const createWebhook = (body: { name: string; url: string }) => api<CreatedWebhook>('/admin/webhooks', { method: 'POST', body })
export const patchWebhook = (id: string, body: { name?: string; url?: string; enabled?: boolean }) =>
  api<Webhook>(`/admin/webhooks/${enc(id)}`, { method: 'PATCH', body })
export const rotateWebhook = (id: string) => api<{ secret: string }>(`/admin/webhooks/${enc(id)}/rotate`, { method: 'POST' })
export const testWebhook = (id: string) => api<{ ok: boolean; status: number | null; error: string | null }>(`/admin/webhooks/${enc(id)}/test`, { method: 'POST' })
export const deleteWebhook = (id: string) => api(`/admin/webhooks/${enc(id)}`, { method: 'DELETE' })
