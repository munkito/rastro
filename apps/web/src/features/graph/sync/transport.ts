import { ApiError, api } from '@/lib/api'
import { fromColumns } from './columns'
import type { ColumnsState } from './columns'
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

/** `GET /state` pedido por adelantado (`prefetchState`), a la espera de que lo recoja la carga. */
const early = new Map<string, { at: number; state: Promise<GraphState> }>()
/** Un estado adelantado más viejo que esto no se usa: se vuelve a pedir. */
const EARLY_TTL_MS = 30_000

/**
 * Pide el estado del grafo antes de que el motor lo necesite (al entrar en la página, en paralelo con
 * el caso y el catálogo). La primera `getState` de `httpTransport(graphId)` lo recoge. Devuelve la
 * limpieza: lo descarta si nadie lo recogió.
 */
export function prefetchState(graphId: string): () => void {
  const state = fetchState(graphId)
  state.catch(() => undefined) // el error lo verá quien lo recoja
  const entry = { at: Date.now(), state }
  early.set(graphId, entry)
  return () => {
    if (early.get(graphId) === entry) early.delete(graphId)
  }
}

/**
 * Esperas antes de reintentar un `GET /state` que el servidor rechaza por ocupado (429 `state_busy`:
 * un estado a la vez por usuario, auditoría F6 · F35), p. ej. al abrir el grafo en dos pestañas.
 */
export const STATE_RETRY_MS = [1_000, 2_000, 4_000] as const

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/** El estado en filas (`format=columns`): la mitad de JSON que generar, enviar y leer (F1.md §2). */
async function fetchState(graphId: string): Promise<GraphState> {
  for (let attempt = 0; ; attempt++) {
    try {
      const cols = await api<ColumnsState>(`/graphs/${graphId}/state`, { query: { format: 'columns' } })
      return fromColumns(cols)
    } catch (e) {
      const busy = e instanceof ApiError && e.status === 429 && e.code === 'state_busy'
      if (!busy || attempt >= STATE_RETRY_MS.length) throw e
      await sleep(STATE_RETRY_MS[attempt] ?? 0)
    }
  }
}

function takeEarly(graphId: string): Promise<GraphState> | null {
  const e = early.get(graphId)
  early.delete(graphId)
  return e && Date.now() - e.at < EARLY_TTL_MS ? e.state : null
}

/** Transporte HTTP de docs/api/F1.md §2 y §3. */
/** Página de `GET /ops`. `more`: el servidor la cortó (por número o por bytes) y quedan más. */
type OpsPage = { version: number; ops: CommittedOp[]; more?: boolean }

function hasMore(page: OpsPage, since: number): boolean {
  if (page.version <= since || page.ops.length === 0) return false
  return page.more ?? page.ops.length >= PAGE
}

export function httpTransport(graphId: string): Transport {
  return {
    getState: () => takeEarly(graphId) ?? fetchState(graphId),
    async getOps(since: number) {
      const ops: CommittedOp[] = []
      let version = since
      for (;;) {
        const page = await api<OpsPage>(`/graphs/${graphId}/ops`, {
          query: { since: version, limit: PAGE },
        })
        ops.push(...page.ops)
        const more = hasMore(page, version)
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
            const page = await api<OpsPage>(`/graphs/${graphId}/ops?since=${version}&limit=${PAGE}`)
            ops.push(...page.ops)
            more = hasMore(page, version)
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
