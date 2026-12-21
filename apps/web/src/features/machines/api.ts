/**
 * Cliente de la API de machines (docs/api/F5.md §1 a §3). Los tipos siguen el contrato; los campos marcados como
 * opcionales que el contrato no fija (`definition`, `transforms`) se usan si llegan y, si no, la interfaz se
 * conforma con lo que hay.
 */
import { api } from '@/lib/api'
import type { MachineDef, MachineProblem, MachineStep } from '@/lib/catalog.generated'

export type ConfirmReason = 'api_key' | 'personal_data'

export interface MachineSummary {
  ref: string
  source: 'package' | 'custom'
  package: string | null
  display_name: string
  display_name_en: string | null
  description: string
  inputs: string[]
  steps: number
  triggers: number
  schedule: string | null
  available: boolean
  unavailable: { transform: string; code: string }[]
  editable: boolean
  version: number | null
  created_by: { id: string; username: string | null } | null
  created_at: string | null
  updated_at: string | null
  /** Transforms que usan sus pasos (opcional: si llega, la lista pinta los chips de requisitos). */
  transforms?: string[]
}

export interface ConfirmStep {
  path: string
  transform: string
  reasons: ConfirmReason[]
}

export interface MachineDisclaimer {
  transform: string
  text: string
  accepted: boolean
}

export interface MachineDetail extends MachineSummary {
  yaml: string
  problems: MachineProblem[]
  confirm_steps: ConfirmStep[]
  disclaimers: MachineDisclaimer[]
  /** Huella de la definición actual (`null` si no carga); se manda al lanzar. */
  definition_sha256?: string | null
  /** La definición ya cargada (opcional: con ella el diálogo de lanzar nombra cada paso). */
  definition?: MachineDef | null
}

export interface ValidateResult {
  valid: boolean
  available: boolean
  problems: MachineProblem[]
  confirm_steps: ConfirmStep[]
  disclaimers: MachineDisclaimer[]
}

export type RunStatus = 'queued' | 'running' | 'paused' | 'waiting_user' | 'waiting_capacity' | 'done' | 'error' | 'cancelled'
export type StepStatus = 'pending' | 'running' | 'done' | 'no_inputs' | 'error' | 'skipped' | 'waiting'

export interface RunPrompt {
  prompt_id: string
  text: string
  expires_at: string
  implicit: boolean
  reasons: ConfirmReason[]
  /** El paso que se va a confirmar, de la definición CONGELADA de la ejecución (no de la machine editable). */
  next_step?: { index: number; step: MachineStep } | null
}

export interface RunStep {
  seq: number
  path: string
  index: number
  kind: string
  status: StepStatus | string
  transform_run_ids: string[]
  inputs: number | null
  outputs: number | null
  note: string | null
  op_seq_from: number | null
  op_seq_to: number | null
  started_at: string | null
  finished_at: string | null
  /** Recuentos de las ejecuciones hijas, si el servidor los manda (como en «Salida»). */
  cached?: number
  failed?: number
}

export interface MachineRun {
  id: string
  graph_id: string
  case_id: string
  machine_ref: string
  display_name: string
  origin: string
  schedule_id: string | null
  status: RunStatus
  step_index: number
  step_seq: number
  steps_total: number
  pause_requested: boolean
  confirmed: boolean
  prompt: RunPrompt | null
  resume_at: string | null
  deadline_at: string | null
  jobs: number
  entities: number
  error: { code: string; message: string } | null
  diff: unknown
  definition_sha256: string
  created_by: { id: string; username: string | null }
  created_at: string
  finished_at: string | null
  steps?: RunStep[]
}

/** Mensajes del WebSocket `/api/ws/machine-runs/{id}` (§3). */
export type MachineRunEvent =
  | { type: 'snapshot'; run: MachineRun }
  | { type: 'status'; status: RunStatus; step_index: number; step_seq: number }
  | { type: 'step_started'; seq: number; path: string; index: number; kind: string }
  | { type: 'step_finished'; seq: number; path: string; index: number; kind: string; status: string; outputs: number; produced: string[]; note: string | null; op_seq_from?: number | null; op_seq_to?: number | null }
  | { type: 'prompt'; prompt: RunPrompt }
  | { type: 'paused' }
  | { type: 'resumed' }
  | { type: 'ops_hint'; graph_id: string; version: number }
  | { type: 'done' | 'error' | 'cancelled'; error: { code: string; message: string } | null }
  | { type: 'ping' }

export const FINAL_STATUSES: ReadonlySet<RunStatus> = new Set(['done', 'error', 'cancelled'])
export const isFinalRun = (s: RunStatus) => FINAL_STATUSES.has(s)

const enc = encodeURIComponent

export const listMachines = () => api<MachineSummary[]>('/machines', { query: { limit: 500 } })
export const getMachine = (ref: string) => api<MachineDetail>(`/machines/${enc(ref)}`)
export const createMachine = (yaml: string) => api<MachineDetail>('/machines', { method: 'POST', body: { yaml } })
export const updateMachine = (ref: string, yaml: string, version: number) =>
  api<MachineDetail>(`/machines/${enc(ref)}`, { method: 'PUT', body: { yaml, version } })
export const deleteMachine = (ref: string) => api(`/machines/${enc(ref)}`, { method: 'DELETE' })
export const duplicateMachine = (ref: string) => api<MachineDetail>(`/machines/${enc(ref)}/duplicate`, { method: 'POST' })
export const validateMachine = (yaml: string, signal?: AbortSignal) =>
  api<ValidateResult>('/machines/validate', { method: 'POST', body: { yaml }, signal })

export interface LaunchBody {
  machine_ref: string
  entity_ids: string[]
  confirm: boolean
  disclaimers_accepted: boolean
  /** Huella de la versión revisada (`definition_sha256` del detalle): si cambió, 409 `machine_changed`. */
  definition_sha256?: string
}
export const launchMachine = (graphId: string, body: LaunchBody) =>
  api<MachineRun>(`/graphs/${enc(graphId)}/machine-runs`, { method: 'POST', body })
export const getMachineRun = (id: string) => api<MachineRun>(`/machine-runs/${enc(id)}`)
export const listGraphRuns = (graphId: string, limit = 1) =>
  api<MachineRun[]>(`/graphs/${enc(graphId)}/machine-runs`, { query: { limit } })
export const controlRun = (id: string, action: 'pause' | 'resume' | 'cancel') =>
  api<MachineRun>(`/machine-runs/${enc(id)}/${action}`, { method: 'POST' })
export const answerPrompt = (id: string, prompt_id: string, answer: 'continue' | 'stop') =>
  api<MachineRun>(`/machine-runs/${enc(id)}/answer`, { method: 'POST', body: { prompt_id, answer } })

export function machineSocketUrl(runId: string, loc: Location = window.location): string {
  return `${loc.protocol === 'https:' ? 'wss' : 'ws'}://${loc.host}/api/ws/machine-runs/${enc(runId)}`
}
