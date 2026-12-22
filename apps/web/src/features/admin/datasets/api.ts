import { api } from '@/lib/api'

/** Estado que calcula el servidor (docs/api/F6b-1.md §2.1); la web solo lo pinta. */
export type DatasetState = 'off' | 'never' | 'running' | 'failed' | 'stale' | 'ok'

export interface DatasetSetting {
  name: string
  type: 'string' | 'integer' | 'number' | 'boolean'
  default: string | number | boolean | null
  value: string | number | boolean | null
  description: string
}

export interface DatasetPartitions {
  ok: number
  empty: number
  failed: number
  pending: number
  oldest: string | null
  newest: string | null
  backfill_days: number
}

/** Un conjunto de datos (`GET /api/admin/datasets`). */
export interface Dataset {
  id: string
  package: string
  package_enabled: boolean
  display_name: string
  display_name_en: string | null
  description: string
  source: { id: string; license: string | null; attribution: string | null; user_agent: string }
  mode: 'snapshot' | 'daily'
  refresh_seconds: number
  enabled: boolean
  enabled_by_default: boolean
  /** Tiene interruptor propio (los que vienen apagados por defecto, como BORME). */
  switch: boolean
  state: DatasetState
  status: 'idle' | 'running' | 'failed'
  generation: number | null
  generation_at: string | null
  records: number
  last_success_at: string | null
  last_error: string | null
  last_error_at: string | null
  next_refresh_at: string | null
  settings: DatasetSetting[]
  partitions: DatasetPartitions | null
}

export interface DatasetList {
  items: Dataset[]
  datasets_enabled: boolean
  contact_email: { set: boolean; invalid: boolean; sources: { id: string; name: string }[] }
}

export type SettingPatch = Record<string, string | number | boolean | null>

export const DATASETS_KEY = ['admin-datasets'] as const

const path = (id: string) => `/admin/datasets/${encodeURIComponent(id)}`

export const listDatasets = () => api<DatasetList>('/admin/datasets')
export const refreshDataset = (id: string) => api<{ queued: boolean }>(`${path(id)}/refresh`, { method: 'POST' })
export const clearDataset = (id: string) => api<{ cleared: number }>(`${path(id)}/clear`, { method: 'POST' })
export const patchDataset = (id: string, body: { enabled?: boolean; settings?: SettingPatch }) => api<Dataset>(path(id), { method: 'PATCH', body })

export const datasetName = (d: Dataset, lang: string) => (lang.startsWith('en') && d.display_name_en ? d.display_name_en : d.display_name)
