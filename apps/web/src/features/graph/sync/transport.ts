import { ApiError, api } from '@/lib/api'
import type { CommittedOp, GraphState, Op, OpResult, PostOutcome, Transport } from './types'

interface Detail {
  loc?: unknown[]
  msg?: string
}

function invalidIndex(data: unknown): { index: number; message: string } {
  const detail = (data as { detail?: unknown } | undefined)?.detail
  if (Array.isArray(detail)) {
    for (const d of detail as Detail[]) {
      const loc = d.loc ?? []
      const at = loc.indexOf('ops')
      const i = at >= 0 ? loc[at + 1] : undefined
      if (typeof i === 'number') return { index: i, message: d.msg ?? '' }
    }
    return { index: -1, message: (detail[0] as Detail | undefined)?.msg ?? '' }
  }
  return { index: -1, message: '' }
}

/** Transporte HTTP de docs/api/F1.md §2 y §3. */
export function httpTransport(graphId: string): Transport {
  return {
    getState: () => api<GraphState>(`/graphs/${graphId}/state`),
    async postOps(baseVersion: number, ops: Op[]): Promise<PostOutcome> {
      try {
        const r = await api<{ version: number; results: OpResult[] }>(`/graphs/${graphId}/ops`, {
          method: 'POST',
          body: { base_version: baseVersion, ops },
        })
        return { kind: 'ok', version: r.version, results: r.results }
      } catch (e) {
        if (!(e instanceof ApiError)) return { kind: 'retry' }
        if (e.status === 0 || e.status === 429 || e.status >= 500) return { kind: 'retry' }
        if (e.status === 409 && e.code === 'version_conflict') {
          const d = e.data as { version: number; ops: CommittedOp[] }
          return { kind: 'conflict', version: d.version, ops: d.ops }
        }
        if (e.status === 422) return { kind: 'invalid', ...invalidIndex(e.data) }
        return { kind: 'fatal', code: e.code }
      }
    },
  }
}
