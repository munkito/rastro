/**
 * Métricas del grafo (F3b-B1): funciones puras, sin nada del navegador, para correr en un Web Worker.
 * Grado (entrada, salida, total), peso de la entidad, PageRank, intermediación (exacta hasta `exactMax`
 * nodos; por encima, con `samples` orígenes elegidos con semilla fija) y comunidades (Louvain, repetible).
 */
import Graph from 'graphology'
import louvain from 'graphology-communities-louvain'
import pagerank from 'graphology-metrics/centrality/pagerank'

export type MetricKind = 'degree_in' | 'degree_out' | 'degree' | 'weight' | 'pagerank' | 'betweenness' | 'community'
export const METRIC_KINDS: readonly MetricKind[] = ['degree_in', 'degree_out', 'degree', 'weight', 'pagerank', 'betweenness', 'community']

export interface MetricInput {
  nodes: { id: string; weight: number }[]
  edges: { source: string; target: string }[]
}
export interface MetricOptions {
  /** Hasta cuántos nodos la intermediación es exacta (Brandes, O(n·m)). */
  exactMax?: number
  /** Orígenes muestreados por encima de `exactMax`. */
  samples?: number
  seed?: number
}
export const BETWEENNESS_EXACT_MAX = 2000
export const BETWEENNESS_SAMPLES = 200
const DEFAULT_SEED = 20261219

/** Generador repetible (mulberry32): mismo resultado con la misma semilla. */
export function seeded(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** Enlaces válidos, sin repetidos ni lazos (dos enlaces entre las mismas entidades cuentan una vez). */
function cleanEdges(input: MetricInput): [string, string][] {
  const ids = new Set(input.nodes.map((n) => n.id))
  const seen = new Set<string>()
  const out: [string, string][] = []
  for (const e of input.edges) {
    if (e.source === e.target || !ids.has(e.source) || !ids.has(e.target)) continue
    const k = `${e.source}\u0000${e.target}`
    if (seen.has(k)) continue
    seen.add(k)
    out.push([e.source, e.target])
  }
  return out
}

function undirected(input: MetricInput): Map<string, string[]> {
  const adj = new Map<string, Set<string>>(input.nodes.map((n) => [n.id, new Set<string>()]))
  for (const [s, t] of cleanEdges(input)) {
    adj.get(s)!.add(t)
    adj.get(t)!.add(s)
  }
  return new Map([...adj].map(([k, v]) => [k, [...v].sort()]))
}

export function computeMetric(kind: MetricKind, input: MetricInput, opts: MetricOptions = {}): Map<string, number> {
  const out = new Map<string, number>(input.nodes.map((n) => [n.id, 0]))
  switch (kind) {
    case 'weight':
      for (const n of input.nodes) out.set(n.id, Number.isFinite(n.weight) ? n.weight : 0)
      return out
    case 'degree_in':
    case 'degree_out':
      for (const [s, t] of cleanEdges(input)) {
        const k = kind === 'degree_in' ? t : s
        out.set(k, out.get(k)! + 1)
      }
      return out
    case 'degree':
      for (const [k, ns] of undirected(input)) out.set(k, ns.length)
      return out
    case 'pagerank':
      return pageRank(input, out)
    case 'betweenness':
      return betweenness(input, opts)
    case 'community':
      return communities(input, opts.seed ?? DEFAULT_SEED)
  }
}

/**
 * graphology guarda vecinos en objetos planos: un id como «constructor» o «__proto__» choca con el prototipo
 * («edge already exists»). Dentro de graphology los nodos se llaman n0, n1…, en el mismo orden.
 */
function internal(ids: string[]): { key: Map<string, string>; back: string[] } {
  return { key: new Map(ids.map((id, i) => [id, `n${i}`])), back: ids }
}

function pageRank(input: MetricInput, out: Map<string, number>): Map<string, number> {
  if (!input.nodes.length) return out
  const { key, back } = internal(input.nodes.map((n) => n.id))
  const g = new Graph({ type: 'directed' })
  for (const k of key.values()) g.addNode(k)
  for (const [s, t] of cleanEdges(input)) g.addEdge(key.get(s)!, key.get(t)!)
  const pr = pagerank(g, { alpha: 0.85, maxIterations: 200, tolerance: 1e-9, getEdgeWeight: null })
  for (const [k, v] of Object.entries(pr)) out.set(back[Number(k.slice(1))]!, v)
  return out
}

/**
 * Brandes sobre el grafo sin dirección, con índices enteros y arrays planos (50.000 nodos). Con todos los
 * orígenes es exacta (cada par se cuenta una vez); con una muestra se escala por n/k.
 */
function betweenness(input: MetricInput, opts: MetricOptions): Map<string, number> {
  const ids = input.nodes.map((n) => n.id).sort()
  const n = ids.length
  const index = new Map(ids.map((id, i) => [id, i]))
  // adyacencia en CSR, sin repetidos
  const pairs = new Set<number>()
  const deg = new Int32Array(n)
  const list: [number, number][] = []
  for (const [s, t] of cleanEdges(input)) {
    const a = index.get(s)!
    const b = index.get(t)!
    const k = Math.min(a, b) * n + Math.max(a, b)
    if (pairs.has(k)) continue
    pairs.add(k)
    list.push([a, b])
    deg[a]!++
    deg[b]!++
  }
  const start = new Int32Array(n + 1)
  for (let i = 0; i < n; i++) start[i + 1] = start[i]! + deg[i]!
  const adj = new Int32Array(start[n]!)
  const fill = start.slice(0, n)
  for (const [a, b] of list) {
    adj[fill[a]!++] = b
    adj[fill[b]!++] = a
  }
  let sources: number[] = Array.from({ length: n }, (_, i) => i)
  if (n > (opts.exactMax ?? BETWEENNESS_EXACT_MAX)) {
    const rnd = seeded(opts.seed ?? DEFAULT_SEED)
    const k = Math.min(opts.samples ?? BETWEENNESS_SAMPLES, n)
    for (let i = 0; i < k; i++) {
      const j = i + Math.floor(rnd() * (n - i))
      ;[sources[i], sources[j]] = [sources[j]!, sources[i]!]
    }
    sources = sources.slice(0, k)
  }
  const cb = new Float64Array(n)
  const sigma = new Float64Array(n)
  const dist = new Int32Array(n)
  const delta = new Float64Array(n)
  const order = new Int32Array(n)
  for (const s of sources) {
    sigma.fill(0)
    dist.fill(-1)
    delta.fill(0)
    sigma[s] = 1
    dist[s] = 0
    order[0] = s
    let head = 0
    let tail = 1
    while (head < tail) {
      const v = order[head++]!
      for (let e = start[v]!; e < start[v + 1]!; e++) {
        const w = adj[e]!
        if (dist[w]! < 0) {
          dist[w] = dist[v]! + 1
          order[tail++] = w
        }
        if (dist[w] === dist[v]! + 1) sigma[w]! += sigma[v]!
      }
    }
    // en orden inverso de distancia; los predecesores de w son sus vecinos a distancia uno menos
    for (let h = tail - 1; h > 0; h--) {
      const w = order[h]!
      for (let e = start[w]!; e < start[w + 1]!; e++) {
        const v = adj[e]!
        if (dist[v] === dist[w]! - 1) delta[v]! += (sigma[v]! / sigma[w]!) * (1 + delta[w]!)
      }
      cb[w]! += delta[w]!
    }
  }
  // sin dirección cada par sale dos veces (desde cada extremo); muestreado, se escala a todos los orígenes
  const scale = n / Math.max(sources.length, 1) / 2
  return new Map(ids.map((id, i) => [id, cb[i]! * scale]))
}

/** Louvain con semilla; las comunidades se numeran por orden del primer id (estable entre llamadas). */
function communities(input: MetricInput, seed: number): Map<string, number> {
  const out = new Map<string, number>()
  if (!input.nodes.length) return out
  const { key, back } = internal([...input.nodes].map((n) => n.id).sort((a, b) => (a < b ? -1 : 1)))
  const g = new Graph({ type: 'undirected' })
  for (const k of key.values()) g.addNode(k)
  for (const [s, t] of cleanEdges(input)) g.mergeEdge(key.get(s)!, key.get(t)!)
  const raw = louvain(g, { rng: seeded(seed) })
  const renum = new Map<number, number>()
  for (const k of g.nodes()) {
    const c = raw[k]!
    if (!renum.has(c)) renum.set(c, renum.size)
    out.set(back[Number(k.slice(1))]!, renum.get(c)!)
  }
  return out
}
