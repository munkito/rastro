import { describe, expect, it } from 'vitest'
import { computeMetric, type MetricInput } from './metrics'

const g = (ids: string[], pairs: [string, string][], weights: Record<string, number> = {}): MetricInput => ({
  nodes: ids.map((id) => ({ id, weight: weights[id] ?? 0 })),
  edges: pairs.map(([source, target]) => ({ source, target })),
})
const obj = (m: Map<string, number>) => Object.fromEntries([...m].map(([k, v]) => [k, Math.round(v * 1000) / 1000]))

describe('grados y peso', () => {
  const input = g(['a', 'b', 'c'], [['a', 'b'], ['a', 'c'], ['b', 'c']], { a: 40 })
  it('de entrada, de salida y total', () => {
    expect(obj(computeMetric('degree_in', input))).toEqual({ a: 0, b: 1, c: 2 })
    expect(obj(computeMetric('degree_out', input))).toEqual({ a: 2, b: 1, c: 0 })
    expect(obj(computeMetric('degree', input))).toEqual({ a: 2, b: 2, c: 2 })
  })
  it('el peso es el de la entidad', () => {
    expect(obj(computeMetric('weight', input))).toEqual({ a: 40, b: 0, c: 0 })
  })
  it('enlaces repetidos y a sí mismo no cuentan dos veces ni rompen', () => {
    const m = computeMetric('degree', g(['a', 'b'], [['a', 'b'], ['a', 'b'], ['a', 'a']]))
    expect(obj(m)).toEqual({ a: 1, b: 1 })
  })
})

describe('PageRank', () => {
  it('en un ciclo todos valen lo mismo y suman 1', () => {
    const m = computeMetric('pagerank', g(['a', 'b', 'c'], [['a', 'b'], ['b', 'c'], ['c', 'a']]))
    for (const v of m.values()) expect(v).toBeCloseTo(1 / 3, 3)
  })
  it('el centro de una estrella entrante es el mayor', () => {
    const m = computeMetric('pagerank', g(['h', 'x', 'y', 'z'], [['x', 'h'], ['y', 'h'], ['z', 'h']]))
    expect(m.get('h')!).toBeGreaterThan(m.get('x')!)
    expect([...m.values()].reduce((a, b) => a + b, 0)).toBeCloseTo(1, 3)
  })
})

describe('intermediación', () => {
  it('estrella: el centro, (n-1)(n-2)/2 caminos; las hojas, 0', () => {
    const m = computeMetric('betweenness', g(['c', '1', '2', '3', '4'], [['c', '1'], ['c', '2'], ['c', '3'], ['c', '4']]))
    expect(obj(m)).toEqual({ c: 6, 1: 0, 2: 0, 3: 0, 4: 0 })
  })
  it('cadena a-b-c-d', () => {
    const m = computeMetric('betweenness', g(['a', 'b', 'c', 'd'], [['a', 'b'], ['b', 'c'], ['c', 'd']]))
    expect(obj(m)).toEqual({ a: 0, b: 2, c: 2, d: 0 })
  })
  it('ciclo de 4: cada uno está en medio de un par por un camino de dos (½)', () => {
    const m = computeMetric('betweenness', g(['a', 'b', 'c', 'd'], [['a', 'b'], ['b', 'c'], ['c', 'd'], ['d', 'a']]))
    expect(obj(m)).toEqual({ a: 0.5, b: 0.5, c: 0.5, d: 0.5 })
  })
  it('por muestreo es repetible con la misma semilla y se acerca a la exacta', () => {
    const ids = Array.from({ length: 60 }, (_, i) => `n${i}`)
    const pairs: [string, string][] = ids.slice(1).map((id, i) => [ids[Math.floor(i / 2)]!, id])
    const input = g(ids, pairs)
    const a = computeMetric('betweenness', input, { exactMax: 10, samples: 30, seed: 42 })
    const b = computeMetric('betweenness', input, { exactMax: 10, samples: 30, seed: 42 })
    expect(obj(a)).toEqual(obj(b))
    const exact = computeMetric('betweenness', input)
    // los más intermedios de la exacta están entre los primeros de la muestra (n1 y n2 casi empatan)
    const top = (m: Map<string, number>, k: number) => [...m].sort((x, y) => y[1] - x[1]).slice(0, k).map(([id]) => id)
    expect(top(a, 3)).toContain(top(exact, 1)[0])
  })
})

describe('comunidades (Louvain)', () => {
  it('separa dos cliques unidos por un solo enlace, y es repetible', () => {
    const ids = ['a1', 'a2', 'a3', 'a4', 'b1', 'b2', 'b3', 'b4']
    const pairs: [string, string][] = []
    for (const side of ['a', 'b'])
      for (let i = 1; i <= 4; i++) for (let j = i + 1; j <= 4; j++) pairs.push([`${side}${i}`, `${side}${j}`])
    pairs.push(['a1', 'b1'])
    const m = computeMetric('community', g(ids, pairs))
    expect(new Set(['a1', 'a2', 'a3', 'a4'].map((k) => m.get(k))).size).toBe(1)
    expect(new Set(['b1', 'b2', 'b3', 'b4'].map((k) => m.get(k))).size).toBe(1)
    expect(m.get('a1')).not.toBe(m.get('b1'))
    expect(obj(computeMetric('community', g(ids, pairs)))).toEqual(obj(m))
  })
})

describe('casos límite', () => {
  it('grafo vacío y nodos aislados', () => {
    expect(computeMetric('pagerank', g([], [])).size).toBe(0)
    const m = computeMetric('betweenness', g(['a', 'b'], []))
    expect(obj(m)).toEqual({ a: 0, b: 0 })
    expect(computeMetric('community', g(['a', 'b'], [])).size).toBe(2)
  })
  it('enlaces a nodos que no están se ignoran', () => {
    expect(obj(computeMetric('degree', g(['a'], [['a', 'zz']])))).toEqual({ a: 0 })
  })
})
