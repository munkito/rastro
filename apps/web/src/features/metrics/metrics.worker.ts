/// <reference lib="webworker" />
/**
 * Worker de métricas (F3b-B1): calcula fuera del hilo de la interfaz.
 * Entrada `{ id, kind, input }`; salida `{ id, values: [id, valor][] }` o `{ id, error: true }`.
 */
import { computeMetric, type MetricInput, type MetricKind } from './metrics'

declare const self: DedicatedWorkerGlobalScope

self.addEventListener('message', (ev: MessageEvent<{ id: number; kind: MetricKind; input: MetricInput }>) => {
  const { id, kind, input } = ev.data
  try {
    self.postMessage({ id, values: [...computeMetric(kind, input)] })
  } catch {
    self.postMessage({ id, error: true })
  }
})
