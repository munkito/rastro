/**
 * Escena de la imagen del grafo (F4b-01/02): lo que se dibuja, ya encuadrado y a escala. Es pura: la
 * reúne `collect.ts` desde sigma y la pintan `svg.ts` (SVG) y `png.ts` (PNG), así los dos formatos sacan
 * lo mismo.
 */

export type ImageTheme = 'light' | 'dark'
export type ImageScope = 'graph' | 'view'

/** Colores del lienzo de DESIGN_SYSTEM (`--canvas`, `--ink`) para cada tema. */
export const IMAGE_THEMES = {
  light: { background: '#ffffff', label: '#14181f', halo: '#ffffff', legend: '#4b5563' },
  dark: { background: '#0a0c10', label: '#e6e9ee', halo: '#0a0c10', legend: '#a1a9b6' },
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
  color: string
  width: number
  head: boolean
  tail: boolean
}

export interface LegendItem {
  color: string
  label: string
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
export function frame(raw: RawScene, o: FrameOptions): Scene {
  const withLabels = raw.nodes.map((n) => ({ ...n, label: o.labels ? cut(n.label) : '' }))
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
  if (rows) w = Math.max(w, 260)
  const k = Math.min(o.scale, MAX_SIDE / Math.max(w, h + legendH))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const edges: SceneEdge[] = []
  for (const e of raw.edges) {
    const a = byId.get(e.source)
    const b = byId.get(e.target)
    if (!a || !b) continue
    edges.push({ x1: a.x * k, y1: a.y * k, x2: b.x * k, y2: b.y * k, r1: a.r * k, r2: b.r * k, color: e.color, width: e.width * k, head: e.head, tail: e.tail })
  }
  return {
    width: Math.max(1, Math.round(w * k)),
    height: Math.max(1, Math.round((h + legendH) * k)),
    k,
    fontSize: FONT * k,
    theme: o.theme,
    nodes: nodes.map((n) => ({ ...n, x: n.x * k, y: n.y * k, r: n.r * k })),
    edges,
    legend: shown,
    legendY: h * k,
    legendMore,
  }
}

/** Geometría de una punta de flecha que acaba en el borde del nodo: tres puntos. */
export function arrowHead(fx: number, fy: number, tx: number, ty: number, r: number, width: number): [number, number][] {
  const len = Math.hypot(tx - fx, ty - fy) || 1
  const ux = (tx - fx) / len
  const uy = (ty - fy) / len
  const size = 4 + width * 3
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
