/** Datos de prueba de la automatización (solo los usan las pruebas). */
import type { TransformInfo } from '@/features/transforms/api'
import type { GraphTrigger, Schedule } from './automationApi'

export const transform = (over: Partial<TransformInfo> = {}): TransformInfo => ({
  id: 'core.rdap.domain', version: '1.0.0', display_name: 'RDAP del dominio', description: '', set: 'core.rdap', source: 'RDAP', inputs: ['rastro.Domain'],
  outputs: [], settings: {}, personal_data: false, active: false, disclaimer: null, disclaimer_accepted: false, requires_api_key: null,
  applies_to: ['rastro.Domain'], quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over,
})

export const trigger = (over: Partial<GraphTrigger> = {}): GraphTrigger => ({
  machine_ref: 'core.watch_domains', display_name: 'Vigilar dominios', enabled: false, enabled_by: null, confirmed: false, disabled_reason: null,
  cursor_seq: 0, updated_at: null, triggers: [{ when: "entity.type == 'rastro.Domain'", run: 'core.rdap.domain', limit: 12 }], ...over,
})

export const schedule = (over: Partial<Schedule> = {}): Schedule => ({
  id: 's1', graph_id: 'g1', machine_ref: 'core.exposed_surface', display_name: 'Superficie expuesta', cron: '0 7 * * 1', tz: 'Europe/Madrid',
  entity_ids: ['e1'], enabled: true, confirmed: true, webhook_id: null, next_run_at: '2026-12-28T06:00:00Z',
  next_runs: ['2026-12-28T06:00:00Z', '2027-01-04T06:00:00Z', '2027-01-11T06:00:00Z'], last_run_id: null, retry_until: null, stopped_reason: null,
  created_by: { id: 'u1', username: 'ana' }, created_at: '2026-12-20T10:00:00Z', updated_at: '2026-12-20T10:00:00Z', ...over,
})
