/**
 * Vista de una ejecución de machine reconstruida con los eventos del WebSocket (docs/api/F5.md §3). Es pura: cada
 * evento da otra vista o la misma. Los eventos llegan de la red, así que se comprueba su forma antes de usarlos.
 */
import type { MachineRun, MachineRunEvent, RunStatus, RunStep } from './api'
import { isFinalRun } from './api'

/** Entidades producidas que se guardan por paso (el servidor manda como mucho 10.000). */
export const MAX_PRODUCED = 10_000

export interface MachineRunView {
  run: MachineRun
  /** Ids producidos por cada paso, por su índice (el número que ve el usuario es índice + 1). */
  produced: Record<number, string[]>
  /** Se perdió la conexión antes del final. */
  stale: boolean
}

const STATUSES: ReadonlySet<string> = new Set(['queued', 'running', 'paused', 'waiting_user', 'waiting_capacity', 'done', 'error', 'cancelled'])
const isStatus = (s: unknown): s is RunStatus => typeof s === 'string' && STATUSES.has(s)
const isInt = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0
const isRun = (r: unknown): r is MachineRun =>
  typeof r === 'object' && r !== null && typeof (r as MachineRun).id === 'string' && isStatus((r as MachineRun).status)

export function fromMachineRun(run: MachineRun): MachineRunView {
  return { run: { ...run, steps: Array.isArray(run.steps) ? run.steps : [] }, produced: {}, stale: false }
}

function upsert(steps: RunStep[], seq: number, patch: Partial<RunStep>): RunStep[] {
  const i = steps.findIndex((s) => s.seq === seq)
  if (i >= 0) return steps.map((s, j) => (j === i ? { ...s, ...patch } : s))
  const fresh: RunStep = {
    seq, path: '', index: 0, kind: '', status: 'running', transform_run_ids: [], inputs: null, outputs: null, note: null,
    op_seq_from: null, op_seq_to: null, started_at: null, finished_at: null, ...patch,
  }
  return [...steps, fresh].sort((a, b) => a.seq - b.seq)
}

const withRun = (v: MachineRunView, patch: Partial<MachineRun>): MachineRunView => ({ ...v, run: { ...v.run, ...patch } })

export function applyMachineEvent(v: MachineRunView, ev: MachineRunEvent): MachineRunView {
  if (typeof ev !== 'object' || ev === null) return v
  const final = isFinalRun(v.run.status)
  const steps = v.run.steps ?? []
  switch (ev.type) {
    case 'snapshot':
      if (final || !isRun(ev.run)) return v
      return { ...fromMachineRun(ev.run), produced: v.produced, stale: false }
    case 'status':
      if (final || !isStatus(ev.status)) return v
      return withRun(v, {
        status: ev.status,
        ...(isInt(ev.step_index) ? { step_index: ev.step_index } : {}),
        ...(isInt(ev.step_seq) ? { step_seq: ev.step_seq } : {}),
      })
    case 'step_started':
      if (final || !isInt(ev.seq) || !isInt(ev.index)) return v
      return withRun(v, {
        status: v.run.status === 'queued' ? 'running' : v.run.status,
        step_index: ev.index,
        step_seq: ev.seq,
        steps: upsert(steps, ev.seq, { path: String(ev.path ?? ''), index: ev.index, kind: String(ev.kind ?? ''), status: 'running' }),
      })
    case 'step_finished': {
      if (!isInt(ev.seq) || !isInt(ev.index)) return v
      const ids = Array.isArray(ev.produced) ? ev.produced.filter((x): x is string => typeof x === 'string').slice(0, MAX_PRODUCED) : []
      const next = withRun(v, {
        steps: upsert(steps, ev.seq, {
          path: String(ev.path ?? ''),
          index: ev.index,
          kind: String(ev.kind ?? ''),
          status: typeof ev.status === 'string' ? ev.status : 'done',
          outputs: isInt(ev.outputs) ? ev.outputs : null,
          note: typeof ev.note === 'string' ? ev.note : null,
          op_seq_from: isInt(ev.op_seq_from) ? ev.op_seq_from : null,
          op_seq_to: isInt(ev.op_seq_to) ? ev.op_seq_to : null,
        }),
      })
      return { ...next, produced: { ...v.produced, [ev.index]: ids } }
    }
    case 'prompt':
      if (final || typeof ev.prompt !== 'object' || ev.prompt === null || typeof ev.prompt.prompt_id !== 'string') return v
      return withRun(v, { status: 'waiting_user', prompt: ev.prompt })
    case 'paused':
      return final ? v : withRun(v, { status: 'paused', pause_requested: false })
    case 'resumed':
      return final ? v : withRun(v, { status: 'running', pause_requested: false, prompt: null })
    case 'done':
    case 'error':
    case 'cancelled': {
      if (final) return v
      const err = typeof ev.error === 'object' && ev.error !== null && typeof ev.error.code === 'string' ? ev.error : null
      return { ...withRun(v, { status: ev.type, error: err, prompt: null, finished_at: new Date().toISOString() }), stale: false }
    }
    default:
      return v
  }
}
