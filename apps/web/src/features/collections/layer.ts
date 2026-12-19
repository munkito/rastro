/**
 * Lleva las colecciones al grafo del lienzo (graphology): un nodo por colección en el centro de sus miembros y un
 * enlace agregado por vecino. Los miembros y sus enlaces siguen en el grafo, pero ocultos (estado `isCollapsed`, que
 * pone `useCollectionStates`): así seleccionar, buscar o filtrar siguen actuando sobre la entidad real.
 */
import type Graph from 'graphology'
import { NODE_SIZE } from '../graph/mirror'
import type { Collection } from './compute'

export const COLLECTION_PREFIX = 'col:'
const EDGE_PREFIX = 'cole:'
export const isCollectionId = (id: string) => id.startsWith(COLLECTION_PREFIX)
export const COLLECTION_SIZE = NODE_SIZE * 1.8

export interface Applied {
  /** Miembros ocultos dentro de una colección. */
  members: Set<string>
  /** Enlaces originales que tocan a algún miembro (se ocultan con ellos). */
  memberEdges: string[]
}

/** Grosor del enlace agregado según cuántos representa (1 a 5 px, en log, como `edgeSize`). */
const aggSize = (n: number) => Math.min(5, 1 + Math.log2(Math.max(1, n)) * 0.5)

/**
 * Sustituye en `graph` los nodos y enlaces de colección por los de `cols`. `label(c)` da el texto del nodo
 * («25 × Dirección IPv4»). Devuelve lo que hay que ocultar.
 */
export function applyCollections(graph: Graph, cols: readonly Collection[], label: (c: Collection) => string): Applied {
  for (const id of graph.nodes()) if (isCollectionId(id)) graph.dropNode(id)
  const memberOf = new Map<string, string>()
  for (const c of cols) for (const m of c.members) memberOf.set(m, c.key)
  const members = new Set<string>()
  for (const c of cols) {
    const live = c.members.filter((m) => graph.hasNode(m))
    if (!live.length) continue
    let x = 0
    let y = 0
    // una posición no finita (dato roto) no puede arrastrar a la colección: se cuenta solo lo finito
    const placed = live.filter((m) => {
      members.add(m)
      const a = graph.getNodeAttributes(m)
      return Number.isFinite(a.x) && Number.isFinite(a.y)
    })
    for (const m of placed) {
      const a = graph.getNodeAttributes(m)
      x += a.x as number
      y += a.y as number
    }
    // en el miembro más cercano al centro, no en el centro: en una estrella el centro es el nodo del que
    // cuelgan, y la colección lo taparía. El sitio de un miembro ya está libre de solapes tras distribuir.
    const cx = x / (placed.length || 1)
    const cy = y / (placed.length || 1)
    let at: { x?: unknown; y?: unknown } = { x: 0, y: 0 }
    let best = Infinity
    for (const m of placed) {
      const a = graph.getNodeAttributes(m)
      const d = ((a.x as number) - cx) ** 2 + ((a.y as number) - cy) ** 2
      if (d < best) [at, best] = [a, d]
    }
    const first = graph.getNodeAttributes(live[0]!)
    graph.addNode(c.key, {
      x: at.x,
      y: at.y,
      size: COLLECTION_SIZE,
      color: first.color,
      image: first.image,
      ring: first.color,
      label: label(c),
      collection: true,
      shape: 'square',
    })
  }
  // enlaces agregados: uno por par (colección, vecino), en cada sentido; un vecino que también está en una
  // colección se dibuja contra esa colección, sumando
  const agg = new Map<string, { s: string; t: string; n: number }>()
  for (const c of cols) {
    if (!graph.hasNode(c.key)) continue
    for (const nb of c.neighbors) {
      const other = memberOf.get(nb.id) ?? nb.id
      if (!graph.hasNode(other)) continue
      const put = (s: string, t: string, n: number) => {
        if (n <= 0 || s === t) return
        const k = `${s}\u0000${t}`
        const cur = agg.get(k)
        // dos colecciones vecinas se ven la una a la otra: el par se cuenta una vez
        if (cur) cur.n = Math.max(cur.n, n)
        else agg.set(k, { s, t, n })
      }
      put(c.key, other, nb.out)
      put(other, c.key, nb.in)
    }
  }
  for (const { s, t, n } of agg.values())
    graph.addEdgeWithKey(`${EDGE_PREFIX}${s}>${t}`, s, t, {
      size: aggSize(n),
      head: 'arrow',
      tail: 'none',
      label: String(n),
      collection: true,
    })
  const memberEdges = new Set<string>()
  for (const m of members) for (const e of graph.edges(m)) if (!e.startsWith(EDGE_PREFIX)) memberEdges.add(e)
  return { members, memberEdges: [...memberEdges] }
}

/** Quita del grafo todo lo de las colecciones. */
export function clearCollections(graph: Graph): void {
  for (const id of graph.nodes()) if (isCollectionId(id)) graph.dropNode(id)
}
