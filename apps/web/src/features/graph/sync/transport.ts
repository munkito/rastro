import { ApiError, api } from '@/lib/api'
import type { CommittedOp, GraphState, Op, OpResult, PostOutcome, Transport } from './types'

interface Detail {
  loc?: unknown[]
  msg?: string
  type?: string
}

function invalidIndex(data: unknown): { index: number; message: string; code?: string } {
  const detail = (data as { detail?: unknown } | undefined)?.detail
  if (Array.isArray(detail)) {
    for (const d of detail as Detail[]) {
      const loc = d.loc ?? []
      const at = loc.indexOf('ops')
      const i = at >= 0 ? loc[at + 1] : undefined
      if (typeof i === 'number') return { index: i, message: d.msg ?? '', ...(d.type ? { code: d.type } : {}) }
    }
    const d0 = detail[0] as Detail | undefined
    return { index: -1, message: d0?.msg ?? '', ...(d0?.type ? { code: d0.type } : {}) }
  }
  return { index: -1, message: '' }
}

const PAGE = 1000

/** Transporte HTTP de docs/api/F1.md §2 y §3. */
export function httpTransport(graphId: string): Transport {
  return {
    getState: () => api<GraphState>(`/graphs/${graphId}/state`),
    async getOps(since: number) {
      const ops: CommittedOp[] = []
      let version = since
      for (;;) {
        const page = await api<{ version: number; ops: CommittedOp[] }>(`/graphs/${graphId}/ops`, {
          query: { since: version, limit: PAGE },
        })
        ops.push(...page.ops)
        const more = page.ops.length >= PAGE && page.version > version
        version = page.version
        if (!more) return { version, ops }
      }
    },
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
          const d = e.data as { version: number; more?: boolean; ops: CommittedOp[] }
          // `more`: el servidor cortó la lista; se pide el resto antes del rebase (F1.md §7)
          const ops = [...d.ops]
          let version = d.version
          let more = d.more === true
          while (more) {
            const page = await api<{ version: number; ops: CommittedOp[] }>(`/graphs/${graphId}/ops?since=${version}&limit=5000`)
            ops.push(...page.ops)
            more = page.ops.length >= 5000 && page.version > version
            version = page.version
            if (!page.ops.length) break
          }
          return { kind: 'conflict', version, ops }
        }
        if (e.status === 422) return { kind: 'invalid', ...invalidIndex(e.data) }
        return { kind: 'fatal', code: e.code }
      }
    },
  }
}
