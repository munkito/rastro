/**
 * Layouts sin interfaz (F3a-07, docs/F3a-PLAN.md §1.4): circular y en bloque por tipo aquí; orgánico
 * (ForceAtlas2) y jerárquico/ortogonal (ELK) en `layoutCompute.ts`, que corre en un Web Worker.
 * Ninguno mueve las fijadas; el resultado conserva el centro de lo que se distribuye.
 */
export interface LayoutNode {
  id: string
  x: number
  y: number
  type: string
  value: string
  pinned: boolean
  /** Factor del icono («Ver por» con tamaño); 1 o ausente sin él. */
  scale?: number
}
export interface LayoutEdge {
  source: string
  target: string
}
export type Positions = Map<string, { x: number; y: number }>

/** Separación entre nodos vecinos en los layouts geométricos (unidades del grafo = px a zoom 1). */
export const SPACING = 70
/** Caja de un nodo a zoom 1: el icono (30) a la izquierda y su etiqueta (Inter 12 px ≈ 7 px por carácter) a la derecha. */
export const NODE_BOX = 30
const LABEL_CHAR = 7
const LABEL_MAX_CHARS = 48
const LABEL_GAP = 10
/** Ancho de icono + etiqueta, con tope para valores muy largos: lo que un vecino a la derecha no debe pisar. */
export const boxWidth = (value: string) => NODE_BOX + LABEL_GAP + Math.min(value.length, LABEL_MAX_CHARS) * LABEL_CHAR
/** Más allá de esto una coordenada se trata como rota (el lienzo no llega ni de lejos). */
export const COORD_MAX = 1e7

export function centroid(nodes: Iterable<{ x: number; y: number }>): { x: number; y: number } {
  let sx = 0
  let sy = 0
  let n = 0
  for (const p of nodes) {
    // una coordenada rota (NaN, infinita o absurda) no arrastra a las demás
    if (!Number.isFinite(p.x) || !Number.isFinite(p.y) || Math.abs(p.x) > COORD_MAX || Math.abs(p.y) > COORD_MAX) continue
    sx += p.x
    sy += p.y
    n++
  }
  return n ? { x: sx / n, y: sy / n } : { x: 0, y: 0 }
}

/** Desplaza `pos` para que su centro quede en `to`. */
export function recenter(pos: Positions, to: { x: number; y: number }): Positions {
  const c = centroid(pos.values())
  const dx = to.x - c.x
  const dy = to.y - c.y
  const out: Positions = new Map()
  for (const [id, p] of pos) out.set(id, { x: p.x + dx, y: p.y + dy })
  return out
}

const movable = (nodes: LayoutNode[]) => nodes.filter((n) => !n.pinned)
const byTypeValue = (a: LayoutNode, b: LayoutNode) =>
  a.type.localeCompare(b.type) || a.value.localeCompare(b.value) || a.id.localeCompare(b.id)

export function circular(nodes: LayoutNode[]): Positions {
  const ns = movable(nodes).sort(byTypeValue)
  const out: Positions = new Map()
  if (!ns.length) return out
  if (ns.length === 1) {
    out.set(ns[0]!.id, { x: ns[0]!.x, y: ns[0]!.y })
    return out
  }
  // arriba y abajo del círculo los vecinos quedan lado a lado: el arco entre dos es el ancho medio de icono + etiqueta
  const step = Math.max(SPACING, ns.reduce((t, n) => t + boxWidth(n.value), 0) / ns.length)
  const r = Math.max(SPACING * 2, (ns.length * step) / (2 * Math.PI))
  ns.forEach((n, i) => {
    const a = (2 * Math.PI * i) / ns.length + Math.PI / 2 // empieza arriba
    out.set(n.id, { x: r * Math.cos(a), y: r * Math.sin(a) })
  })
  return recenter(out, centroid(ns))
}

/** Cada tipo en su bloque cuadrado; los bloques, en filas de ancho parecido. */
export function blockByType(nodes: LayoutNode[]): Positions {
  const groups = new Map<string, LayoutNode[]>()
  for (const n of movable(nodes).sort(byTypeValue)) {
    const g = groups.get(n.type)
    if (g) g.push(n)
    else groups.set(n.type, [n])
  }
  const out: Positions = new Map()
  if (!groups.size) return out
  // columnas tan anchas como la etiqueta más larga del bloque, para que no se pisen en la fila
  const blocks = [...groups.values()].map((g) => {
    const side = Math.ceil(Math.sqrt(g.length))
    const col = Math.max(SPACING, ...g.map((n) => boxWidth(n.value) + SPACING / 2))
    return { g, side, col, width: side * col }
  })
  const area = blocks.reduce((s, b) => s + b.width * b.side * SPACING, 0)
  const rowWidth = Math.max(...blocks.map((b) => b.width), Math.sqrt(area) * 1.5)
  const GAP = 2 * SPACING // hueco entre bloques
  let cx = 0
  let cy = 0
  let rowH = 0
  for (const { g, side, col, width } of blocks) {
    if (cx > 0 && cx + width > rowWidth) {
      cx = 0
      cy += rowH + GAP
      rowH = 0
    }
    // filas de arriba abajo en pantalla (en sigma la y crece hacia arriba)
    g.forEach((n, i) => out.set(n.id, { x: cx + (i % side) * col, y: -(cy + Math.floor(i / side) * SPACING) }))
    cx += width + GAP
    rowH = Math.max(rowH, side * SPACING)
  }
  return recenter(out, centroid(movable(nodes)))
}

/** Solo las posiciones que cambian de verdad (más de medio px), y nunca las de fijadas. */
export function changedPositions(nodes: LayoutNode[], pos: Positions): { id: string; x: number; y: number }[] {
  const out: { id: string; x: number; y: number }[] = []
  for (const n of nodes) {
    if (n.pinned) continue
    const p = pos.get(n.id)
    if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.y)) continue
    if (Math.abs(p.x - n.x) > 0.5 || Math.abs(p.y - n.y) > 0.5) out.push({ id: n.id, x: p.x, y: p.y })
  }
  return out
}
