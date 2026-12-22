import type { JobInfo, RunEvent, RunInfo, RunStatus } from './api'

export const MAX_LOG_LINES = 500

export interface LogLine {
  n: number
  jobId: string | null
  level: 'debug' | 'info' | 'warning' | 'error'
  message: string
  /** Cuota agotada de la fuente (`source_quota`): línea de aviso con su tiempo de espera, en segundos. */
  quota?: { retryAfter: number | null }
}

/** Estado de una ejecución en el panel de salida (se reconstruye con los eventos del WebSocket). */
export interface RunView {
  id: string
  transformId: string
  title: string
  status: RunStatus
  total: number
  finished: number
  failed: number
  cached: number
  results: number
  jobs: Record<string, JobInfo>
  logs: LogLine[]
  /** Se perdió la conexión antes del final: el estado puede no estar al día. */
  stale: boolean
  /** Valor de la entrada cuando es una sola entidad (F6: «Dominio del correo · prensa@acme.example»). */
  input: string | null
  /** Cuántas entidades de entrada tiene la ejecución. */
  inputCount: number
}

const FINAL: ReadonlySet<RunStatus> = new Set(['done', 'cancelled', 'error'])
export const isFinal = (s: RunStatus) => FINAL.has(s)

export function fromRun(run: RunInfo, title: string, input: string | null = null): RunView {
  const jobs = Object.fromEntries((Array.isArray(run.jobs) ? run.jobs : []).map((j) => [j.id, j]))
  return { ...counts(jobs), id: run.id, transformId: run.transform_id, title, status: run.status, total: run.total, finished: run.finished, failed: run.failed, jobs, logs: [], stale: false, input, inputCount: Array.isArray(run.jobs) ? run.jobs.length : 0 }
}

function counts(jobs: Record<string, JobInfo>) {
  const list = Object.values(jobs)
  return { cached: list.filter((j) => j.cached).length, results: list.reduce((n, j) => n + (j.results || 0), 0) }
}

const LEVELS: ReadonlySet<string> = new Set(['debug', 'info', 'warning', 'error'])
/** Un nivel desconocido llega como `info`: la vista solo tiene icono para los cuatro del contrato. */
const levelOf = (l: unknown): LogLine['level'] => (typeof l === 'string' && LEVELS.has(l) ? (l as LogLine['level']) : 'info')

const isRun = (r: unknown): r is RunInfo => typeof r === 'object' && r !== null && Array.isArray((r as RunInfo).jobs) && typeof (r as RunInfo).status === 'string'

let logN = 0
function log(v: RunView, line: Omit<LogLine, 'n'>): LogLine[] {
  const logs = [...v.logs, { ...line, n: ++logN }]
  return logs.length > MAX_LOG_LINES ? logs.slice(logs.length - MAX_LOG_LINES) : logs
}

/** Aplica un evento. Es puro: devuelve otra vista o la misma si no cambia nada. */
export function applyEvent(v: RunView, ev: RunEvent): RunView {
  switch (ev.type) {
    case 'snapshot': {
      // el snapshot llega el primero; si llega tarde, no deshace un final ni acepta datos rotos
      if (isFinal(v.status) || !isRun(ev.run)) return v
      const next = fromRun(ev.run, v.title, v.input)
      return { ...next, logs: v.logs }
    }
    case 'job': {
      // solo jobs propios de la ejecución (`__proto__` o `constructor` no cuentan)
      if (typeof ev.job_id !== 'string' || !Object.hasOwn(v.jobs, ev.job_id)) return v
      const cur = v.jobs[ev.job_id]!
      const job: JobInfo = {
        ...cur,
        status: ev.status,
        cached: ev.cached ?? cur.cached,
        results: ev.results ?? cur.results,
        error: ev.error ?? (ev.status === 'error' ? cur.error : null),
        error_code: ev.status === 'error' ? (ev.error_code ?? cur.error_code ?? null) : null,
        retry_after: ev.status === 'error' ? (ev.retry_after ?? cur.retry_after ?? null) : null,
      }
      const jobs = { ...v.jobs, [ev.job_id]: job }
      const finished = Object.values(jobs).filter((j) => isFinal(j.status)).length
      const failed = Object.values(jobs).filter((j) => j.status === 'error').length
      const status: RunStatus = v.status === 'queued' && ev.status === 'running' ? 'running' : v.status
      const quota = ev.status === 'error' && job.error_code === 'source_quota'
      const logs =
        ev.status === 'error' && ev.error
          ? log(v, quota ? { jobId: ev.job_id, level: 'warning', message: ev.error, quota: { retryAfter: job.retry_after ?? null } } : { jobId: ev.job_id, level: 'error', message: ev.error })
          : v.logs
      return { ...v, ...counts(jobs), jobs, finished, failed, status, logs }
    }
    case 'log':
      return { ...v, logs: log(v, { jobId: ev.job_id ?? null, level: levelOf(ev.level), message: String(ev.message ?? '') }) }
    case 'done':
      return { ...v, status: ev.status, finished: ev.finished, failed: ev.failed, stale: false }
    case 'cancelled':
      return { ...v, status: 'cancelled' }
    default:
      return v
  }
}
