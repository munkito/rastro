import { describe, expect, it } from 'vitest'
import { BETWEENNESS_EXACT_MAX, BETWEENNESS_SAMPLES, computeMetric, METRIC_KINDS, seeded, type MetricInput, type MetricKind } from '../metrics'

const E = (...p: [string, string][]) => p.map(([source, target]) => ({ source, target }))
const g = (ids: string[], edges: [string, string][], w?: Record<string, number>): MetricInput => ({
  nodes: ids.map((id) => ({ id, weight: w?.[id] ?? 1 })),
  edges: E(...edges),
})
const empty: MetricInput = { nodes: [], edges: [] }

describe('F3b-03 métricas: grafo vacío y un solo nodo', () => {
  it('F3b-03: grafo vacío devuelve un mapa vacío para cada métrica, sin lanzar', () => {
    for (const k of METRIC_KINDS) {
      let r = new Map<string, number>()
      expect(() => (r = computeMetric(k, empty))).not.toThrow()
      expect(r.size).toBe(0)
    }
  })

  it('F3b-03: un nodo suelto: todas las métricas dan un valor finito', () => {
    for (const k of METRIC_KINDS) {
      const r = computeMetric(k, g(['a'], []))
      expect([...r.keys()]).toEqual(['a'])
      expect(Number.isFinite(r.get('a')!)).toBe(true)
    }
  })

  it('F3b-03: un nodo suelto: grado 0, intermediación 0, PageRank 1 (o el único posible)', () => {
    expect(computeMetric('degree', g(['a'], [])).get('a')).toBe(0)
    expect(computeMetric('betweenness', g(['a'], [])).get('a')).toBe(0)
    expect(computeMetric('pagerank', g(['a'], [])).get('a')).toBeCloseTo(1, 6)
  })

  it('F3b-03: todas las métricas devuelven exactamente una entrada por nodo, en cualquier grafo', () => {
    const inp = g(['a', 'b', 'c', 'd', 'e'], [['a', 'b'], ['b', 'c'], ['c', 'a'], ['d', 'd']])
    for (const k of METRIC_KINDS) expect([...computeMetric(k, inp).keys()].sort()).toEqual(['a', 'b', 'c', 'd', 'e'])
  })
})

describe('F3b-03 métricas: lazos y duplicados', () => {
  it('F3b-03: un lazo no suma grado', () => {
    const r = computeMetric('degree', g(['a', 'b'], [['a', 'a'], ['a', 'b']]))
    expect(r.get('a')).toBe(1)
    expect(computeMetric('degree_in', g(['a'], [['a', 'a']])).get('a')).toBe(0)
    expect(computeMetric('degree_out', g(['a'], [['a', 'a']])).get('a')).toBe(0)
  })

  it('F3b-03: enlaces repetidos cuentan una vez (entrada, salida y total)', () => {
    const inp = g(['a', 'b'], [['a', 'b'], ['a', 'b'], ['a', 'b']])
    expect(computeMetric('degree_out', inp).get('a')).toBe(1)
    expect(computeMetric('degree_in', inp).get('b')).toBe(1)
    expect(computeMetric('degree', inp).get('a')).toBe(1)
  })

  it('F3b-03: enlaces a entidades que no existen se ignoran sin lanzar', () => {
    const inp = g(['a', 'b'], [['a', 'b'], ['a', 'x'], ['y', 'b'], ['y', 'x']])
    for (const k of METRIC_KINDS) expect(() => computeMetric(k, inp)).not.toThrow()
    expect(computeMetric('degree', inp).get('a')).toBe(1)
    expect([...computeMetric('pagerank', inp).keys()].sort()).toEqual(['a', 'b'])
  })

  it('F3b-03: dos enlaces opuestos a→b y b→a: mismo grado total en ambos y acotado por entrada/salida', () => {
    const inp = g(['a', 'b'], [['a', 'b'], ['b', 'a']])
    const d = computeMetric('degree', inp)
    expect(d.get('a')).toBe(d.get('b'))
    const i = computeMetric('degree_in', inp).get('a')!
    const o = computeMetric('degree_out', inp).get('a')!
    expect(d.get('a')!).toBeGreaterThanOrEqual(Math.max(i, o))
    expect(d.get('a')!).toBeLessThanOrEqual(i + o)
  })

  it('F3b-03: el grado total está entre max(entrada, salida) y entrada + salida en un grafo aleatorio', () => {
    const r = seeded(7)
    const ids = Array.from({ length: 60 }, (_, i) => `n${i}`)
    const edges: [string, string][] = Array.from({ length: 300 }, () => [ids[Math.floor(r() * 60)]!, ids[Math.floor(r() * 60)]!])
    const inp = g(ids, edges)
    const [i, o, t] = (['degree_in', 'degree_out', 'degree'] as MetricKind[]).map((k) => computeMetric(k, inp))
    for (const id of ids) {
      expect(t!.get(id)!).toBeGreaterThanOrEqual(Math.max(i!.get(id)!, o!.get(id)!))
      expect(t!.get(id)!).toBeLessThanOrEqual(i!.get(id)! + o!.get(id)!)
    }
  })

  it('F3b-03: ids con nombres de Object.prototype (constructor, toString, valueOf) funcionan (PageRank vía graphology las confunde con aristas heredadas)', () => {
    const ids = ['valueOf', 'constructor', 'toString', 'hasOwnProperty']
    const inp = g(ids, [['valueOf', 'constructor'], ['constructor', 'toString'], ['toString', 'hasOwnProperty']])
    for (const k of METRIC_KINDS) {
      let r = new Map<string, number>()
      expect(() => (r = computeMetric(k, inp))).not.toThrow()
      expect([...r.keys()].sort()).toEqual([...ids].sort())
    }
    expect(computeMetric('degree', inp).get('constructor')).toBe(2)
  })
})

describe('F3b-03 métricas: peso', () => {
  it('F3b-03: el peso no finito (NaN, ±Infinity) se vuelve 0', () => {
    const r = computeMetric('weight', g(['a', 'b', 'c', 'd'], [], { a: NaN, b: Infinity, c: -Infinity, d: 4 }))
    expect([r.get('a'), r.get('b'), r.get('c'), r.get('d')]).toEqual([0, 0, 0, 4])
  })

  it('F3b-03: el peso negativo o cero se devuelve tal cual (la escala decide)', () => {
    const r = computeMetric('weight', g(['a', 'b'], [], { a: -2, b: 0 }))
    expect(r.get('a')).toBe(-2)
    expect(r.get('b')).toBe(0)
  })
})

describe('F3b-03 métricas: PageRank', () => {
  it('F3b-03: suma 1 en un grafo con componentes desconectadas, lazos y nodos colgantes', () => {
    const inp = g(['a', 'b', 'c', 'd', 'e', 'f'], [['a', 'b'], ['b', 'c'], ['d', 'e'], ['f', 'f']])
    const r = computeMetric('pagerank', inp)
    expect([...r.values()].reduce((a, b) => a + b, 0)).toBeCloseTo(1, 4)
    for (const v of r.values()) {
      expect(Number.isFinite(v)).toBe(true)
      expect(v).toBeGreaterThan(0)
    }
  })

  it('F3b-03: en una estrella dirigida hacia el centro, el centro tiene el mayor PageRank', () => {
    const ids = ['c', ...Array.from({ length: 10 }, (_, i) => `l${i}`)]
    const r = computeMetric('pagerank', g(ids, ids.slice(1).map((l) => [l, 'c'] as [string, string])))
    for (const l of ids.slice(1)) expect(r.get('c')!).toBeGreaterThan(r.get(l)!)
  })

  it('F3b-03: simetría: un ciclo da el mismo valor a todos', () => {
    const ids = ['a', 'b', 'c', 'd']
    const r = computeMetric('pagerank', g(ids, [['a', 'b'], ['b', 'c'], ['c', 'd'], ['d', 'a']]))
    for (const id of ids) expect(r.get(id)).toBeCloseTo(0.25, 5)
  })

  it('F3b-03: solo lazos y nodos aislados no producen NaN', () => {
    const r = computeMetric('pagerank', g(['a', 'b'], [['a', 'a'], ['b', 'b']]))
    for (const v of r.values()) expect(Number.isFinite(v)).toBe(true)
  })
})

describe('F3b-03 métricas: intermediación', () => {
  it('F3b-03: cadena a-b-c: solo el del medio es intermediario', () => {
    const r = computeMetric('betweenness', g(['a', 'b', 'c'], [['a', 'b'], ['b', 'c']]))
    expect(r.get('a')).toBe(0)
    expect(r.get('c')).toBe(0)
    expect(r.get('b')!).toBeGreaterThan(0)
  })

  it('F3b-03: estrella de 6 hojas: el centro intermedia los 15 pares (exacta)', () => {
    const ids = ['c', 'l1', 'l2', 'l3', 'l4', 'l5', 'l6']
    const r = computeMetric('betweenness', g(ids, ids.slice(1).map((l) => ['c', l] as [string, string])))
    expect(r.get('c')).toBeCloseTo(15, 6)
    for (const l of ids.slice(1)) expect(r.get(l)).toBe(0)
  })

  it('F3b-03: el sentido de los enlaces no cambia la intermediación (se calcula sin dirección)', () => {
    const a = computeMetric('betweenness', g(['a', 'b', 'c'], [['a', 'b'], ['b', 'c']]))
    const b = computeMetric('betweenness', g(['a', 'b', 'c'], [['b', 'a'], ['c', 'b']]))
    expect([...a].sort()).toEqual([...b].sort())
  })

  it('F3b-03: componentes desconectadas: no hay intermediación entre ellas y no hay NaN', () => {
    const inp = g(['a', 'b', 'c', 'x', 'y', 'z'], [['a', 'b'], ['b', 'c'], ['x', 'y'], ['y', 'z']])
    const r = computeMetric('betweenness', inp)
    expect(r.get('b')).toBe(r.get('y'))
    for (const v of r.values()) expect(Number.isFinite(v)).toBe(true)
  })

  it('F3b-03: lazos y duplicados no cambian la intermediación', () => {
    const base = computeMetric('betweenness', g(['a', 'b', 'c'], [['a', 'b'], ['b', 'c']]))
    const noisy = computeMetric('betweenness', g(['a', 'b', 'c'], [['a', 'b'], ['a', 'b'], ['b', 'b'], ['b', 'c'], ['c', 'c']]))
    expect([...noisy].sort()).toEqual([...base].sort())
  })

  it('F3b-03: por encima de exactMax es repetible con la misma semilla', () => {
    const r = seeded(3)
    const ids = Array.from({ length: 80 }, (_, i) => `n${i}`)
    const edges: [string, string][] = Array.from({ length: 200 }, () => [ids[Math.floor(r() * 80)]!, ids[Math.floor(r() * 80)]!])
    const inp = g(ids, edges)
    const o = { exactMax: 10, samples: 15, seed: 42 }
    const a = computeMetric('betweenness', inp, o)
    const b = computeMetric('betweenness', inp, o)
    expect([...b]).toEqual([...a])
  })

  it('F3b-03: por defecto (sin semilla) también es repetible entre llamadas', () => {
    const ids = Array.from({ length: 60 }, (_, i) => `n${i}`)
    const edges: [string, string][] = ids.slice(1).map((id, i) => [ids[i]!, id])
    const inp = g(ids, edges)
    const o = { exactMax: 5, samples: 8 }
    expect([...computeMetric('betweenness', inp, o)]).toEqual([...computeMetric('betweenness', inp, o)])
  })

  it('F3b-03: el orden de nodos y enlaces en la entrada no cambia el resultado muestreado', () => {
    const ids = Array.from({ length: 50 }, (_, i) => `n${i}`)
    const edges: [string, string][] = ids.slice(1).map((id, i) => [ids[i]!, id])
    const o = { exactMax: 5, samples: 10, seed: 1 }
    const a = computeMetric('betweenness', g(ids, edges), o)
    const b = computeMetric('betweenness', g([...ids].reverse(), [...edges].reverse()), o)
    for (const id of ids) expect(b.get(id)).toBeCloseTo(a.get(id)!, 6)
  })

  it('F3b-03: con samples ≥ n el muestreo cae en exacta o iguala a la exacta (sin sesgo por n/k)', () => {
    const ids = Array.from({ length: 12 }, (_, i) => `n${i}`)
    const edges: [string, string][] = ids.slice(1).map((id, i) => [ids[i]!, id])
    const exact = computeMetric('betweenness', g(ids, edges))
    const sampled = computeMetric('betweenness', g(ids, edges), { exactMax: 3, samples: 1000, seed: 5 })
    for (const id of ids) expect(sampled.get(id)!).toBeCloseTo(exact.get(id)!, 6)
  })

  it('F3b-03: samples 0, negativo o NaN no dan NaN ni lanzan', () => {
    const ids = Array.from({ length: 20 }, (_, i) => `n${i}`)
    const edges: [string, string][] = ids.slice(1).map((id, i) => [ids[i]!, id])
    for (const samples of [0, -5, NaN]) {
      let r = new Map<string, number>()
      expect(() => (r = computeMetric('betweenness', g(ids, edges), { exactMax: 2, samples }))).not.toThrow()
      for (const v of r.values()) expect(Number.isFinite(v)).toBe(true)
    }
  })

  it('F3b-03: las constantes del plan: exacta hasta 2000, muestra de 200', () => {
    expect(BETWEENNESS_EXACT_MAX).toBe(2000)
    expect(BETWEENNESS_SAMPLES).toBe(200)
  })

  it('RNF-04: 3.000 nodos (por encima de la exacta) calculan en menos de 5 s', () => {
    const ids = Array.from({ length: 3000 }, (_, i) => `n${i}`)
    const edges: [string, string][] = ids.slice(1).map((id, i) => [ids[Math.floor(i / 2)]!, id])
    const t = performance.now()
    const r = computeMetric('betweenness', g(ids, edges))
    expect(performance.now() - t).toBeLessThan(5000)
    expect(r.size).toBe(3000)
  })
})

describe('F3b-03 métricas: comunidades (Louvain)', () => {
  const clique = (p: string, n: number): [string, string][] => {
    const out: [string, string][] = []
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) out.push([`${p}${i}`, `${p}${j}`])
    return out
  }
  const ids = (p: string, n: number) => Array.from({ length: n }, (_, i) => `${p}${i}`)

  it('F3b-03: dos cliques unidos por un solo enlace: dos comunidades', () => {
    const inp = g([...ids('a', 6), ...ids('b', 6)], [...clique('a', 6), ...clique('b', 6), ['a0', 'b0']])
    const r = computeMetric('community', inp)
    expect(new Set(r.values()).size).toBe(2)
    expect(new Set(ids('a', 6).map((i) => r.get(i))).size).toBe(1)
    expect(new Set(ids('b', 6).map((i) => r.get(i))).size).toBe(1)
    expect(r.get('a1')).not.toBe(r.get('b1'))
  })

  it('F3b-03: es repetible: mismas comunidades en llamadas sucesivas', () => {
    const inp = g([...ids('a', 8), ...ids('b', 8), ...ids('c', 8)], [...clique('a', 8), ...clique('b', 8), ...clique('c', 8), ['a0', 'b0'], ['b1', 'c1']])
    const a = computeMetric('community', inp)
    for (let i = 0; i < 5; i++) expect([...computeMetric('community', inp)]).toEqual([...a])
  })

  it('F3b-03: nodos aislados: cada uno su comunidad (o ninguna compartida arbitrariamente), sin NaN', () => {
    const r = computeMetric('community', g(['a', 'b', 'c'], []))
    expect(r.size).toBe(3)
    for (const v of r.values()) expect(Number.isFinite(v)).toBe(true)
    expect(new Set(r.values()).size).toBe(3)
  })

  it('F3b-03: solo lazos: sin lanzar y valores finitos', () => {
    const r = computeMetric('community', g(['a', 'b'], [['a', 'a'], ['b', 'b']]))
    for (const v of r.values()) expect(Number.isFinite(v)).toBe(true)
  })

  it('F3b-03: componentes desconectadas nunca comparten comunidad', () => {
    const inp = g([...ids('a', 5), ...ids('b', 5)], [...clique('a', 5), ...clique('b', 5)])
    const r = computeMetric('community', inp)
    const A = new Set(ids('a', 5).map((i) => r.get(i)))
    const B = new Set(ids('b', 5).map((i) => r.get(i)))
    for (const x of A) expect(B.has(x)).toBe(false)
  })

  it('F3b-03: los números de comunidad no dependen del orden de los nodos de la entrada (estables)', () => {
    const nodes = [...ids('a', 5), ...ids('b', 5)]
    const edges = [...clique('a', 5), ...clique('b', 5), ['a0', 'b0'] as [string, string]]
    const x = computeMetric('community', g(nodes, edges))
    const y = computeMetric('community', g([...nodes].reverse(), [...edges].reverse()))
    // misma partición (puede cambiar la numeración, pero no quiénes van juntos)
    for (const i of nodes) for (const j of nodes) expect(x.get(i) === x.get(j)).toBe(y.get(i) === y.get(j))
  })
})

describe('F3b-03 métricas: generador con semilla', () => {
  it('F3b-03: seeded repite la secuencia con la misma semilla y difiere con otra', () => {
    const a = seeded(1)
    const b = seeded(1)
    const c = seeded(2)
    const sa = Array.from({ length: 20 }, a)
    expect(Array.from({ length: 20 }, b)).toEqual(sa)
    expect(Array.from({ length: 20 }, c)).not.toEqual(sa)
  })

  it('F3b-03: seeded da valores en [0, 1), también con semillas raras (0, negativa, NaN, enorme)', () => {
    for (const s of [0, -1, NaN, 2 ** 53, 1e300]) {
      const r = seeded(s)
      for (let i = 0; i < 200; i++) {
        const v = r()
        expect(v).toBeGreaterThanOrEqual(0)
        expect(v).toBeLessThan(1)
      }
    }
  })
})

describe('RNF-04 métricas: escala', () => {
  it('RNF-04: 50.000 nodos y 100.000 enlaces: grado y PageRank terminan en un tiempo razonable (< 10 s)', () => {
    const n = 50_000
    const ids = Array.from({ length: n }, (_, i) => `n${i}`)
    const r = seeded(11)
    const edges: [string, string][] = Array.from({ length: 100_000 }, () => [ids[Math.floor(r() * n)]!, ids[Math.floor(r() * n)]!])
    const inp = g(ids, edges)
    const t = performance.now()
    expect(computeMetric('degree', inp).size).toBe(n)
    expect(computeMetric('pagerank', inp).size).toBe(n)
    expect(performance.now() - t).toBeLessThan(10_000)
  }, 30_000)
})
