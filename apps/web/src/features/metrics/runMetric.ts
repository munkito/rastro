import type { GraphModel } from '../graph/sync/model'
import type { MetricInput, MetricKind } from './metrics'

let worker: Worker | null = null
let nextId = 1
const make = () => new Worker(new URL('./metrics.worker.ts', import.meta.url), { type: 'module' })

/** Entrada de las métricas: todas las entidades del grafo (también las ocultas: la métrica es del grafo) y sus enlaces. */
export function metricInput(model: GraphModel): MetricInput {
  return {
    nodes: [...model.entities.values()].map((e) => ({ id: e.id, weight: e.weight })),
    edges: [...model.links.values()].map((l) => ({ source: l.source_id, target: l.target_id })),
  }
}

/** Calcula una métrica en el Web Worker (uno compartido, creado al primer uso). */
export function runMetric(kind: MetricKind, input: MetricInput): Promise<Map<string, number>> {
  worker ??= make()
  const w = worker
  const id = nextId++
  return new Promise((resolve, reject) => {
    const onMsg = (ev: MessageEvent) => {
      const m = ev.data as { id: number; values?: [string, number][]; error?: boolean }
      if (m.id !== id) return
      w.removeEventListener('message', onMsg)
      if (m.values) resolve(new Map(m.values))
      else reject(new Error('failed'))
    }
    w.addEventListener('message', onMsg)
    w.addEventListener('error', () => reject(new Error('failed')), { once: true })
    w.postMessage({ id, kind, input })
  })
}
