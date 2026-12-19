import { computeMetric } from './metrics'
import type { GraphModel } from '../graph/sync/model'
import type { MetricInput, MetricKind } from './metrics'

let worker: Worker | null = null
let nextId = 1
const make = () => new Worker(new URL('./metrics.worker.ts', import.meta.url), { type: 'module' })

/** Entrada de las métricas: las entidades visibles (sin las ocultas) y los enlaces entre ellas. */
export function metricInput(model: GraphModel, hidden: ReadonlySet<string> = new Set()): MetricInput {
  const nodes = [...model.entities.values()].filter((e) => !hidden.has(e.id)).map((e) => ({ id: e.id, weight: e.weight }))
  const edges = [...model.links.values()]
    .filter((l) => !hidden.has(l.source_id) && !hidden.has(l.target_id))
    .map((l) => ({ source: l.source_id, target: l.target_id }))
  return { nodes, edges }
}

/** Calcula una métrica en el Web Worker (uno compartido, creado al primer uso). */
export function runMetric(kind: MetricKind, input: MetricInput): Promise<Map<string, number>> {
  // sin Web Worker (pruebas, navegadores antiguos) se calcula aquí mismo
  if (typeof Worker === 'undefined') return Promise.resolve(computeMetric(kind, input))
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
