/**
 * Escena de la imagen del grafo (F4b-01/02): lo que se dibuja, ya encuadrado y a escala. Es pura: la
 * reúne `collect.ts` desde sigma y la pintan `svg.ts` (SVG) y `png.ts` (PNG), así los dos formatos sacan
 * lo mismo.
 */

export type ImageTheme = 'light' | 'dark'
export type ImageScope = 'graph' | 'view'

/** Colores del lienzo de DESIGN_SYSTEM (`--canvas`, `--ink`) para cada tema. */
export const IMAGE_THEMES = {
  light: { background: '#ffffff', label: '#14181f', halo: '#ffffff', legend: '#4b5563', edge: 'rgba(75,85,99,0.6)' },
  dark: { background: '#0a0c10', label: '#e6e9ee', halo: '#0a0c10', legend: '#a1a9b6', edge: 'rgba(161,169,182,0.6)' },
} as const

export const MAX_SIDE = 8000
export const MAX_LABEL = 60
/** Con más entidades las etiquetas se tapan entre sí (como en el lienzo, `LABEL_ALWAYS_MAX_NODES`). */
export const LABEL_MAX_NODES = 2000
export const LEGEND_MAX_ITEMS = 24
const PAD = 24
const FONT = 12
const LEGEND_ROW = 18

export interface SceneNode {
  id: string
  x: number
  y: number
  r: number
  color: string
  label: string
  /** URI `data:` del icono del tipo (o vacío). */
  icon: string
  opacity: number
  /** Color del aro de marcador, si lo tiene. */
  ring?: string
}

export interface RawEdge {
  source: string
  target: string
  /** Color propio del enlace; vacío: el neutro del tema de la imagen (no el de la aplicación). */
  color: string
  width: number
  head: boolean
  tail: boolean
}

export interface LegendItem {
  color: string
  label: string
  /** Icono del tipo (`data:`): dos tipos de la misma categoría comparten color. */
  icon?: string
}

export interface RawScene {
  nodes: SceneNode[]
  edges: RawEdge[]
  legend: LegendItem[]
}

export interface SceneEdge {
  x1: number
  y1: number
  x2: number
  y2: number
  r1: number
  r2: number
  color: string
  width: number
  head: boolean
  tail: boolean
}

export interface Scene {
  width: number
  height: number
  /** Escala aplicada (2 en un PNG a 2×; menos si no cabía en 8.000 px). */
  k: number
  fontSize: number
  theme: ImageTheme
  nodes: SceneNode[]
  edges: SceneEdge[]
  legend: LegendItem[]
  /** Arriba de la leyenda, debajo de todo el grafo. */
  legendY: number
  legendMore: number
}

export interface FrameOptions {
  scope: ImageScope
  /** Tamaño de la vista (px), para «lo que se ve». */
  viewport: { width: number; height: number }
  scale: number
  theme: ImageTheme
  /** Con muchas entidades las etiquetas se tapan entre sí: no se ponen. */
  labels: boolean
}

const cut = (s: string) => (s.length > MAX_LABEL ? `${s.slice(0, MAX_LABEL)}…` : s)
/** Ancho aproximado de una etiqueta a 12 px, para dejarle sitio a la derecha del nodo. */
const labelWidth = (s: string) => (s ? 6 + s.length * 7 : 0)

/**
 * Fondo de la etiqueta, del color del lienzo: así ningún enlace la tacha. `textWidth` es el ancho medido
 * (lienzo 2D) o, sin medida (SVG), una estimación holgada.
 */
export function labelPlate(n: SceneNode, k: number, textWidth?: number): { x: number; y: number; w: number; h: number } {
  const w = textWidth ?? n.label.length * 7 * k
  return { x: n.x + n.r + 3 * k, y: n.y - 8 * k, w: w + 3 * k, h: 16 * k }
}

function bbox(nodes: SceneNode[]) {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const n of nodes) {
    x0 = Math.min(x0, n.x - n.r)
    y0 = Math.min(y0, n.y - n.r)
    x1 = Math.max(x1, n.x + n.r + labelWidth(n.label))
    y1 = Math.max(y1, n.y + n.r)
  }
  return nodes.length ? { x0, y0, x1, y1 } : { x0: 0, y0: 0, x1: 200, y1: 100 }
}

/** Encuadra y escala la escena: el grafo entero con margen o la vista tal cual, más la leyenda debajo. */
const fin = (v: number) => typeof v === 'number' && Number.isFinite(v)
const clamp = (v: number, lo: number, hi: number, fallback: number) => (fin(v) ? Math.min(hi, Math.max(lo, v)) : fallback)
/** Coordenada útil: ni NaN ni infinitos, y dentro de un plano razonable. */
const COORD = 1e7

/** Lo que llega de sigma (o de cualquiera) se sanea: sin un número válido, la entidad no sale. */
function sane(raw: RawScene, labels: boolean): RawScene {
  const nodes = raw.nodes
    .filter((n) => fin(n.x) && fin(n.y) && Math.abs(n.x) <= COORD && Math.abs(n.y) <= COORD)
    .map((n) => ({ ...n, r: clamp(n.r, 0.5, 500, 6), opacity: clamp(n.opacity, 0, 1, 1), label: labels ? cut(String(n.label ?? '')) : '' }))
  const edges = raw.edges.map((e) => ({ ...e, width: clamp(e.width, 0.5, 20, 1) }))
  const legend = raw.legend.map((l) => ({ ...l, label: cut(String(l.label ?? '')) }))
  return { nodes, edges, legend }
}

export function frame(input: RawScene, opts: FrameOptions): Scene {
  const raw = sane(input, opts.labels)
  const viewport = {
    width: clamp(opts.viewport.width, 1, MAX_SIDE, 800),
    height: clamp(opts.viewport.height, 1, MAX_SIDE, 600),
  }
  const o = { ...opts, viewport, scale: fin(opts.scale) && opts.scale > 0 ? Math.min(opts.scale, 4) : 1 }
  const withLabels = raw.nodes
  let nodes: SceneNode[]
  let w: number
  let h: number
  if (o.scope === 'view') {
    ;({ width: w, height: h } = o.viewport)
    nodes = withLabels.filter((n) => n.x + n.r >= 0 && n.y + n.r >= 0 && n.x - n.r <= w && n.y - n.r <= h)
  } else {
    const b = bbox(withLabels)
    nodes = withLabels.map((n) => ({ ...n, x: n.x - b.x0 + PAD, y: n.y - b.y0 + PAD }))
    w = b.x1 - b.x0 + 2 * PAD
    h = b.y1 - b.y0 + 2 * PAD
  }
  const shown = raw.legend.slice(0, LEGEND_MAX_ITEMS)
  const legendMore = raw.legend.length - shown.length
  const rows = shown.length + (legendMore > 0 ? 1 : 0)
  const legendH = rows ? PAD + rows * LEGEND_ROW : 0
  if (rows) w = Math.max(w, 2 * PAD + 18 + Math.max(...shown.map((l) => labelWidth(l.label)), 40))
  const k = Math.min(o.scale, MAX_SIDE / Math.max(w, h + legendH))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const edges: SceneEdge[] = []
  for (const e of raw.edges) {
    const a = byId.get(e.source)
    const b = byId.get(e.target)
    if (!a || !b) continue
    const color = e.color || IMAGE_THEMES[o.theme].edge
    edges.push({ x1: a.x * k, y1: a.y * k, x2: b.x * k, y2: b.y * k, r1: a.r * k, r2: b.r * k, color, width: e.width * k, head: e.head, tail: e.tail })
  }
  const scaled = nodes.map((n) => ({ ...n, x: n.x * k, y: n.y * k, r: n.r * k }))
  return {
    width: Math.max(1, Math.round(w * k)),
    height: Math.max(1, Math.round((h + legendH) * k)),
    k,
    fontSize: FONT * k,
    theme: o.theme,
    nodes: dropOverlappingLabels(scaled, k),
    edges,
    legend: shown,
    legendY: h * k,
    legendMore,
  }
}

/**
 * Como la rejilla de etiquetas del lienzo (DESIGN_SYSTEM §8): una etiqueta que pisaría otra ya puesta no sale. Van
 * primero las de los nodos más grandes.
 */
function dropOverlappingLabels(nodes: SceneNode[], k: number): SceneNode[] {
  const cell = 64 * k
  const grid = new Map<string, [number, number, number, number][]>()
  const order = nodes.map((_, i) => i).sort((a, b) => nodes[b]!.r - nodes[a]!.r)
  const out = nodes.slice()
  for (const i of order) {
    const n = nodes[i]!
    if (!n.label) continue
    const box: [number, number, number, number] = [n.x + n.r + 4 * k, n.y - 8 * k, n.x + n.r + labelWidth(n.label) * k, n.y + 8 * k]
    const cells: string[] = []
    for (let cx = Math.floor(box[0] / cell); cx <= Math.floor(box[2] / cell); cx++)
      for (let cy = Math.floor(box[1] / cell); cy <= Math.floor(box[3] / cell); cy++) cells.push(`${cx},${cy}`)
    const hit = cells.some((c) => grid.get(c)?.some((b) => b[0] < box[2] && box[0] < b[2] && b[1] < box[3] && box[1] < b[3]))
    if (hit) {
      out[i] = { ...n, label: '' }
      continue
    }
    for (const c of cells) grid.set(c, [...(grid.get(c) ?? []), box])
  }
  return out
}

/** Geometría de una punta de flecha que acaba en el borde del nodo: tres puntos (`k`: escala de la imagen). */
export function arrowHead(fx: number, fy: number, tx: number, ty: number, r: number, width: number, k = 1): [number, number][] {
  const len = Math.hypot(tx - fx, ty - fy) || 1
  const ux = (tx - fx) / len
  const uy = (ty - fy) / len
  const size = 4 * k + width * 3
  const px = tx - ux * r
  const py = ty - uy * r
  const bx = px - ux * size
  const by = py - uy * size
  return [
    [px, py],
    [bx - uy * size * 0.5, by + ux * size * 0.5],
    [bx + uy * size * 0.5, by - ux * size * 0.5],
  ]
}

export const LEGEND_LAYOUT = { pad: PAD, row: LEGEND_ROW }
