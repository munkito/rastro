/**
 * Layouts caros (F3a-07): ForceAtlas2 y ELK. Corren dentro de `layout.worker.ts`; aquí no hay nada
 * del navegador, para poder probarlos en Vitest.
 */
import Graph from 'graphology'
import forceAtlas2 from 'graphology-layout-forceatlas2'
import { fitRatio, labelClashes, separateLabels, type View } from './labelFit'
import { blockByType, boxWidth, centroid, circular, NODE_BOX, recenter, type LayoutEdge, type LayoutNode, type Positions } from './layouts'

export type LayoutKind = 'organic' | 'hierarchical' | 'orthogonal' | 'circular' | 'block'
/** AUTO: hacia abajo o hacia la derecha, la que deje ver todas las etiquetas al encuadrar. */
export type Direction = 'AUTO' | 'DOWN' | 'UP' | 'RIGHT' | 'LEFT'
export interface LayoutRequest {
  kind: LayoutKind
  nodes: LayoutNode[]
  edges: LayoutEdge[]
  direction?: Direction
  /** Tamaño del lienzo en píxeles: para que las etiquetas quepan en su encuadre. */
  view?: View
}
/** ELK no escala a grafos enormes: por encima, se pide distribuir una selección. */
export const ELK_MAX_NODES = 5000
/** «Automática» prueba las dos direcciones hasta este tamaño; por encima, hacia abajo. */
export const AUTO_TRY_BOTH_MAX = 500
/** ForceAtlas2 por pasos: entre paso y paso se atiende «Parar». */
export const FA2_STEP = 20
export const FA2_MAX_ITERATIONS = 600

export class LayoutError extends Error {
  constructor(readonly code: 'too_big' | 'failed') {
    super(code)
  }
}

function toGraph(nodes: LayoutNode[], edges: LayoutEdge[]): Graph {
  const g = new Graph({ type: 'undirected', multi: false, allowSelfLoops: false })
  for (const n of nodes) g.addNode(n.id, { x: n.x, y: n.y, fixed: n.pinned, size: 1 })
  for (const e of edges) if (e.source !== e.target && g.hasNode(e.source) && g.hasNode(e.target)) g.mergeEdge(e.source, e.target)
  return g
}

/**
 * ForceAtlas2 desde las posiciones actuales (así «reanudar» sigue donde se paró). `onStep` recibe
 * el avance (0..1) y devuelve false para parar: el resultado es el del último paso.
 */
export async function organic(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  onStep: (done: number) => boolean | Promise<boolean> = () => true,
): Promise<Positions> {
  const g = toGraph(nodes, edges)
  const out: Positions = new Map()
  if (g.order < 2) return out
  // nodos todos en el mismo punto: ForceAtlas2 no los separa; se reparten en círculo antes
  const pts = nodes.map((n) => `${n.x},${n.y}`)
  if (new Set(pts).size < Math.min(nodes.length, 2)) for (const [id, p] of circular(nodes)) g.mergeNodeAttributes(id, p)
  const settings = { ...forceAtlas2.inferSettings(g), barnesHutOptimize: g.order > 500, adjustSizes: false }
  for (let it = 0; it < FA2_MAX_ITERATIONS; it += FA2_STEP) {
    forceAtlas2.assign(g, { iterations: FA2_STEP, settings })
    if (!(await onStep(Math.min(1, (it + FA2_STEP) / FA2_MAX_ITERATIONS)))) break
  }
  const before = centroid(nodes.filter((n) => !n.pinned))
  // ForceAtlas2 trabaja a escala pequeña: se amplía para que los nodos no se pisen a zoom 1
  const raw: Positions = new Map()
  g.forEachNode((id, a) => {
    if (!a.fixed) raw.set(id, { x: a.x as number, y: a.y as number })
  })
  const scale = spread(raw)
  for (const [id, p] of raw) out.set(id, { x: p.x * scale, y: p.y * scale })
  return out.size ? recenter(out, before) : out
}

/** Factor para que la distancia media al vecino más cercano sea de unos 90 (muestreado). */
function spread(pos: Positions): number {
  const ps = [...pos.values()]
  if (ps.length < 2) return 1
  const sample = ps.length > 400 ? ps.filter((_, i) => i % Math.ceil(ps.length / 400) === 0) : ps
  let sum = 0
  for (const p of sample) {
    let best = Infinity
    for (const q of ps) if (q !== p) best = Math.min(best, Math.hypot(p.x - q.x, p.y - q.y))
    sum += best
  }
  const mean = sum / sample.length
  return mean > 0 && Number.isFinite(mean) ? 90 / mean : 1
}

/** Jerárquico (capas) u ortogonal (capas con aristas en ángulo recto y nodos alineados). */
export async function layered(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  direction: Direction,
  orthogonal: boolean,
  view?: View,
): Promise<Positions> {
  if (direction !== 'AUTO') return layeredOnce(nodes, edges, direction, orthogonal)
  const down = await layeredOnce(nodes, edges, 'DOWN', orthogonal)
  // ELK dos veces solo en grafos pequeños, que es donde las etiquetas pueden caber todas
  if (!view || down.size < 2 || down.size > AUTO_TRY_BOTH_MAX) return down
  const right = await layeredOnce(nodes, edges, 'RIGHT', orthogonal)
  const labels = new Map(nodes.map((n) => [n.id, n.value]))
  const ratio = (pos: Positions) =>
    fitRatio(
      [...pos].map(([id, p]) => ({ ...p, label: labels.get(id) ?? '' })),
      view,
    )
  // a menor escala de encuadre, más grande se ve y más etiquetas caben; a igualdad, hacia abajo
  return ratio(right) < ratio(down) * 0.9 ? right : down
}

async function layeredOnce(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  direction: Exclude<Direction, 'AUTO'>,
  orthogonal: boolean,
): Promise<Positions> {
  const free = nodes.filter((n) => !n.pinned)
  if (free.length > ELK_MAX_NODES) throw new LayoutError('too_big')
  const ids = new Set(free.map((n) => n.id))
  // ELK pesa ~1,5 MB: solo se carga si se pide un layout por capas
  const { default: ELK } = await import('elkjs/lib/elk.bundled.js')
  const elk = new ELK()
  const graph = {
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': direction,
      'elk.spacing.nodeNode': '40',
      'elk.layered.spacing.nodeNodeBetweenLayers': '90',
      'elk.spacing.componentComponent': '80',
      'elk.edgeRouting': orthogonal ? 'ORTHOGONAL' : 'POLYLINE',
      'elk.layered.nodePlacement.strategy': orthogonal ? 'BRANDES_KOEPF' : 'NETWORK_SIMPLEX',
      'elk.layered.nodePlacement.bk.fixedAlignment': 'BALANCED',
    },
    children: free.map((n) => ({ id: n.id, width: boxWidth(n.value), height: NODE_BOX })),
    edges: edges
      .filter((e) => e.source !== e.target && ids.has(e.source) && ids.has(e.target))
      .map((e, i) => ({ id: `e${i}`, sources: [e.source], targets: [e.target] })),
  }
  let res
  try {
    res = await elk.layout(graph)
  } catch {
    throw new LayoutError('failed')
  }
  const out: Positions = new Map()
  // ELK cuenta la y hacia abajo y sigma hacia arriba: se invierte para que «hacia abajo» lo sea en pantalla.
  // El icono está en el extremo izquierdo de la caja (la etiqueta va a su derecha).
  for (const c of res.children ?? []) out.set(c.id, { x: (c.x ?? 0) + NODE_BOX / 2, y: -((c.y ?? 0) + NODE_BOX / 2) })
  return out.size ? recenter(out, centroid(free)) : out
}

export async function computeLayout(req: LayoutRequest, onStep?: (done: number) => boolean | Promise<boolean>): Promise<Positions> {
  if (req.view && (req.kind === 'hierarchical' || req.kind === 'orthogonal') && (req.direction ?? 'AUTO') === 'AUTO')
    return bestLayered(req, req.view)
  const pos = await rawLayout(req, onStep)
  return req.view ? withRoomForLabels(pos, req.nodes, req.view, req.kind === 'organic' || req.kind === 'circular') : pos
}

/**
 * Por capas en AUTO: hacia abajo y hacia la derecha, cada uno ya separado para sus etiquetas, y gana el que deja
 * leer más; a igualdad, el que se ve más grande (y hacia abajo si apenas cambia). Elegir antes de separar no
 * basta: una columna que parece caber puede no dejar sitio a las etiquetas al encuadrar.
 */
async function bestLayered(req: LayoutRequest, view: View): Promise<Positions> {
  const orthogonal = req.kind === 'orthogonal'
  const down = withRoomForLabels(await layeredOnce(req.nodes, req.edges, 'DOWN', orthogonal), req.nodes, view, false)
  if (down.size < 2 || down.size > AUTO_TRY_BOTH_MAX) return down
  const right = withRoomForLabels(await layeredOnce(req.nodes, req.edges, 'RIGHT', orthogonal), req.nodes, view, false)
  const score = (pos: Positions) => {
    const pts = req.nodes.map((n) => ({ ...(pos.get(n.id) ?? n), label: n.value, scale: n.scale }))
    const r = fitRatio(pts, view)
    return { clashes: labelClashes(pts, r), r }
  }
  const d = score(down)
  const r = score(right)
  if (r.clashes !== d.clashes) return r.clashes < d.clashes ? right : down
  return r.r < d.r * 0.9 ? right : down
}

/** Separa lo que haga falta para que todas las etiquetas se lean al encuadrar (los fijados cuentan, quietos). */
function withRoomForLabels(pos: Positions, nodes: LayoutNode[], view: View, compact: boolean): Positions {
  const ps = nodes.map((n) => {
    const p = pos.get(n.id)
    return { id: n.id, x: p?.x ?? n.x, y: p?.y ?? n.y, label: n.value, pinned: n.pinned || !p, scale: n.scale }
  })
  separateLabels(ps, view, compact)
  const out: Positions = new Map()
  for (const p of ps) if (pos.has(p.id)) out.set(p.id, { x: p.x, y: p.y })
  return out
}

async function rawLayout(req: LayoutRequest, onStep?: (done: number) => boolean | Promise<boolean>): Promise<Positions> {
  switch (req.kind) {
    case 'circular':
      return circular(req.nodes)
    case 'block':
      return blockByType(req.nodes)
    case 'organic':
      return organic(req.nodes, req.edges, onStep)
    case 'hierarchical':
      return layered(req.nodes, req.edges, req.direction ?? 'AUTO', false, req.view)
    case 'orthogonal':
      return layered(req.nodes, req.edges, req.direction ?? 'AUTO', true, req.view)
    default:
      throw new LayoutError('failed')
  }
}
