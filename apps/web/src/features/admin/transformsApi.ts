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
  /** Condiciones que se aceptan al activar un paquete apagado por defecto (F6b-2, D2). */
  disclaimer?: string | null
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
export const setPackage = (id: string, enabled: boolean, acceptTerms = false) =>
  api(`/admin/packages/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: acceptTerms ? { enabled, accept_terms: true } : { enabled },
  })

/** Si activar este paquete exige aceptar antes sus condiciones (mismo criterio que el API). */
export const needsTerms = (p: AdminPackage, on: boolean) => on && !p.enabled_by_default && !!p.disclaimer

// F6b-2 (ADR 0016): asistente de claves
export type KeyCheckResult = 'valid' | 'rejected' | 'quota' | 'unreachable' | 'unknown'
export interface KeySource {
  source_id: string
  package: string
  package_name: string
  package_enabled: boolean
  disclaimer: string | null
  auth: string
  docs_url: string | null
  key_url: string | null
  signup_url: string | null
  license: string | null
  quota: string | null
  checkable: boolean
  check_cost: 'none' | 'quota' | null
  configured: boolean
}
export const listOrgKeySources = () => api<KeySource[]>('/admin/key-sources')
export const checkKey = (source: string, secret?: string) =>
  api<{ source_id: string; result: KeyCheckResult; stored: boolean }>(`/admin/api-keys/${encodeURIComponent(source)}/check`, {
    method: 'POST',
    body: secret === undefined ? {} : { secret },
  })
/** Solo enlaces https: el manifiesto es de un tercero y no debe colar `javascript:`. */
export const safeHttps = (url: string | null | undefined) => (url && /^https:\/\/[^\s]+$/.test(url) ? url : null)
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
