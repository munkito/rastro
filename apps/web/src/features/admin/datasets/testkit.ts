import type { Dataset, DatasetList } from './api'

export const dataset = (over: Partial<Dataset> = {}): Dataset => ({
  id: 'infra.tor_exits', package: 'infra', package_enabled: true, display_name: 'Nodos de salida de Tor', display_name_en: 'Tor exit nodes', description: '',
  source: { id: 'tor', license: 'CC0', attribution: null, user_agent: 'default' },
  mode: 'snapshot', refresh_seconds: 3600, enabled: true, enabled_by_default: true, switch: false,
  state: 'ok', status: 'idle', generation: 12, generation_at: '2026-12-22T09:00:05Z', records: 1987,
  last_success_at: '2026-12-22T10:00:04Z', last_error: null, last_error_at: null, next_refresh_at: '2026-12-22T11:00:04Z',
  settings: [], partitions: null, ...over,
})

export const BOE = dataset({
  id: 'registries.boe', package: 'registries', display_name: 'Sumarios del BOE', display_name_en: 'BOE summaries', mode: 'daily', state: 'stale', records: 12345,
  source: { id: 'boe', license: 'Reutilización BOE', attribution: 'Agencia Estatal Boletín Oficial del Estado', user_agent: 'default' },
  partitions: { ok: 85, empty: 4, failed: 1, pending: 0, oldest: '2026-09-23', newest: '2026-12-21', backfill_days: 90 },
  settings: [{ name: 'backfill_days', type: 'integer', default: 90, value: 90, description: 'Días hacia atrás' }],
})
export const BORME = dataset({ id: 'registries.borme', package: 'registries', display_name: 'BORME', display_name_en: null, switch: true, enabled: false, enabled_by_default: false, state: 'off', records: 0, last_success_at: null, next_refresh_at: null })
export const EU = dataset({
  id: 'sanctions.eu', package: 'sanctions', display_name: 'Sanciones de la UE', display_name_en: 'EU sanctions', state: 'failed', records: 5400,
  last_error: 'La UE cambió el token público; pon el nuevo en la administración', last_error_at: '2026-12-22T10:30:00Z',
  settings: [{ name: 'token', type: 'string', default: 'abc', value: 'abc', description: 'Token público' }],
})

export const list = (items: Dataset[], over: Partial<DatasetList> = {}): DatasetList => ({
  items, datasets_enabled: true, contact_email: { set: true, invalid: false, sources: [] }, ...over,
})
