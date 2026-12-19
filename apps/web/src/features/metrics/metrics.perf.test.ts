import { describe, expect, it } from 'vitest'
import { computeMetric, METRIC_KINDS, type MetricInput } from './metrics'

/** 50.000 entidades y ~75.000 enlaces, repetible. */
function big(): MetricInput {
  let seed = 3
  const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31)
  const nodes = Array.from({ length: 50_000 }, (_, i) => ({ id: `n${i}`, weight: i % 101 }))
  const edges = []
  for (let i = 1; i < 50_000; i++) edges.push({ source: `n${Math.floor(rnd() * i)}`, target: `n${i}` })
  for (let i = 0; i < 25_000; i++) edges.push({ source: `n${Math.floor(rnd() * 50_000)}`, target: `n${Math.floor(rnd() * 50_000)}` })
  return { nodes, edges }
}

// corren en el worker: no bloquean la interfaz, pero el usuario espera el resultado
describe('métricas con 50.000 entidades', () => {
  const input = big()
  for (const kind of METRIC_KINDS)
    it(`${kind} en menos de 5 s`, () => {
      const t = performance.now()
      const m = computeMetric(kind, input)
      expect(m.size).toBe(50_000)
      expect(performance.now() - t).toBeLessThan(5_000)
    }, 30_000)
})
