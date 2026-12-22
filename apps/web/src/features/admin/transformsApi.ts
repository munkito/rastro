import { api } from '@/lib/api'

export type SettingType = 'string' | 'integer' | 'number' | 'boolean'
export interface SettingDecl {
  type: SettingType
  default?: string | number | boolean
  description?: string
}
export type SettingValue = string | number | boolean

export interface AdminPackage {
  id: string
  name: string
  version: string | null
  enabled: boolean
  enabled_by_default: boolean
}

export interface AdminTransform {
  id: string
  display_name: string
  description: string
  set: string
  source: string
  package: string
  enabled: boolean
  own_enabled: boolean
  personal_data: boolean
  /** Deja rastro en el objetivo: contacta directamente con él (F6c-03). */
  active: boolean
  /** Viene de un servidor remoto (F6 · E3): `server` es su nombre y `package` es `remote.<servidor>`. */
  remote?: boolean
  server?: string | null
  requires_api_key: string | null
  contact_email_required?: boolean
  contact_email_missing?: boolean
  settings_schema: Record<string, SettingDecl>
  default_cache_ttl: number
  default_timeout: number
  settings: Record<string, SettingValue>
  cache_ttl: number | null
  timeout: number | null
  user_daily_quota: number | null
  user_monthly_quota: number | null
}

export interface TransformPatch {
  enabled?: boolean
  settings?: Record<string, SettingValue>
  cache_ttl?: number | null
  timeout?: number | null
  user_daily_quota?: number | null
  user_monthly_quota?: number | null
}

export interface ApiKeyRow {
  id: string
  source_id: string
  owner: string | null
  scope: 'org' | 'user'
  daily_quota: number | null
  monthly_quota: number | null
  created_at: string
  updated_at: string
}

export const listAdminTransforms = () => api<{ packages: AdminPackage[]; transforms: AdminTransform[] }>('/admin/transforms')
export const setPackage = (id: string, enabled: boolean) =>
  api(`/admin/packages/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: { enabled },
  })
export const patchTransform = (id: string, body: TransformPatch) => api(`/admin/transforms/${encodeURIComponent(id)}`, { method: 'PUT', body })

export type KeyScope = 'org' | 'user'
const keysPath = (scope: KeyScope) => (scope === 'org' ? '/admin/api-keys' : '/me/api-keys')
export const listKeys = (scope: KeyScope) => api<ApiKeyRow[]>(keysPath(scope))
export const listKeySources = () => api<string[]>('/me/api-key-sources')
export const putKey = (
  scope: KeyScope,
  body: {
    source_id: string
    secret: string
    daily_quota?: number | null
    monthly_quota?: number | null
  },
) => api(keysPath(scope), { method: 'PUT', body })
export const deleteKey = (scope: KeyScope, source: string) => api(`${keysPath(scope)}/${encodeURIComponent(source)}`, { method: 'DELETE' })
