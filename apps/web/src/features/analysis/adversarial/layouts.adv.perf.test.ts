// Pruebas de tiempo: se ejecutan aparte y de una en una (`npm run test:perf`), sin la CPU compartida
// con el resto de ficheros; `npm test` las deja fuera (vite.config.ts).
import { describe, expect, it } from 'vitest'
import type { LayoutEdge, LayoutNode, Positions } from '../layouts'
import { computeLayout } from '../layoutCompute'

const N = (id: string, over: Partial<LayoutNode> = {}): LayoutNode => ({ id, x: 0, y: 0, type: 'T', value: id, pinned: false, ...over })
const many = (n: number, f: (i: number) => Partial<LayoutNode> = () => ({})) => Array.from({ length: n }, (_, i) => N(`n${i}`, { x: i, y: i * 2, ...f(i) }))
const finite = (p: Positions) => [...p.values()].every((v) => Number.isFinite(v.x) && Number.isFinite(v.y))
const edgesOf = (nodes: LayoutNode[]): LayoutEdge[] => nodes.slice(1).map((n, i) => ({ source: nodes[i]!.id, target: n.id }))

describe('F3a-07 tiempos (adversariales)', () => {
  it('F3a-07: computeLayout de 4.000 nodos organic con parada inmediata es rápido', async () => {
    const nodes = many(4000, (i) => ({ x: i % 70, y: Math.floor(i / 70) }))
    const t = performance.now()
    const p = await computeLayout({ kind: 'organic', nodes, edges: edgesOf(nodes) }, () => false)
    expect(performance.now() - t).toBeLessThan(10_000)
    expect(finite(p)).toBe(true)
  })
})
