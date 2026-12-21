/** Datos de prueba de machines (solo los usan las pruebas). */
import type { MachineDetail, MachineRun, MachineSummary, RunStep } from './api'

export const baseRun = (over: Partial<MachineRun> = {}): MachineRun => ({
  id: 'mr1', graph_id: 'g1', case_id: 'c1', machine_ref: 'core.domain_footprint', display_name: 'Huella de dominio', origin: 'manual',
  schedule_id: null, status: 'queued', step_index: 0, step_seq: 0, steps_total: 3, pause_requested: false, confirmed: false, prompt: null,
  resume_at: null, deadline_at: null, jobs: 0, entities: 0, error: null, diff: null, definition_sha256: 'x',
  created_by: { id: 'u1', username: 'ana' }, created_at: '2026-12-21T10:00:00Z', finished_at: null, steps: [], ...over,
})

export const step = (over: Partial<RunStep> = {}): RunStep => ({
  seq: 1, path: '0', index: 0, kind: 'run', status: 'done', transform_run_ids: [], inputs: 1, outputs: 2, note: null,
  op_seq_from: null, op_seq_to: null, started_at: null, finished_at: null, ...over,
})

export const summary = (over: Partial<MachineSummary> = {}): MachineSummary => ({
  ref: 'core.domain_footprint', source: 'package', package: 'core', display_name: 'Huella de dominio', display_name_en: 'Domain footprint',
  description: 'Subdominios, IP y puertos de un dominio.', inputs: ['rastro.Domain'], steps: 3, triggers: 0, schedule: null, available: true,
  unavailable: [], editable: false, version: null, created_by: null, created_at: null, updated_at: null, ...over,
})

export const YAML = `display_name: Mi huella
input: rastro.Domain
steps:
  - run: core.dns.domain_to_ipv4
  - filter:
      where: entity.ip_scope == 'public'
  - prompt_user: ¿Seguir?
`

export const detail = (over: Partial<MachineDetail> = {}): MachineDetail => ({
  ...summary(),
  yaml: YAML,
  problems: [],
  confirm_steps: [],
  disclaimers: [],
  definition: {
    display_name: 'Huella de dominio',
    input: 'rastro.Domain',
    steps: [{ run: 'core.dns.domain_to_ipv4' }, { filter: { where: "entity.ip_scope == 'public'" } }, { prompt_user: '¿Seguir?' }],
  },
  ...over,
})
