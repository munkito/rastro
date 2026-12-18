import { MIN_SPACING } from './paste/detect'

/**
 * Rejilla de etiquetas de sigma: como mucho una etiqueta por celda (en píxeles de pantalla) a zoom 1.
 * La celda no puede ser mayor que la separación mínima del pegado: con 190 px, dos entidades
 * pegadas a 120–170 px caían en la misma celda y una se quedaba sin etiqueta aunque no se tocaran
 * (verificación de F1, captura 06).
 */
export const LABEL_GRID_CELL = MIN_SPACING
export const LABEL_DENSITY = 0.35

interface Candidate {
  key: string
  size: number
  x: number
  y: number
}
interface Cell {
  c: number
  r: number
  items: Candidate[]
}
interface Viewport {
  x1: number
  y1: number
  x2: number
  y2: number
}

/** Alto de una etiqueta en pantalla (Inter 12 px y su halo), para detectar solapes. */
export const LABEL_HEIGHT_PX = 16

/** El mismo orden que sigma: más grande primero y, a igual tamaño, por clave. */
const compare = (a: Candidate, b: Candidate) => (a.size !== b.size ? b.size - a.size : a.key > b.key ? 1 : -1)
/** Clave numérica de celda: sin cadenas por nodo en cada `process()` (50.000 nodos). */
const cellKey = (c: number, r: number) => (c + 2 ** 20) * 2 ** 21 + (r + 2 ** 20)

/**
 * Sustituye a la rejilla de etiquetas de sigma 4.1.2, que solo tiene celdas dentro del tamaño del
 * lienzo a zoom 1 (cámara nula). Con `autoRescale: false`, un grafo más grande que la pantalla deja
 * fuera de la rejilla los nodos alejados del centro: sus índices se salen de las filas y columnas y
 * nunca reciben etiqueta, por mucho que se acerque el zoom (verificación de F1, captura 14). Esta
 * rejilla no tiene límites: guarda las celdas por coordenadas.
 *
 * Además, si recibe `labelWidth`, descarta las etiquetas que se solaparían con otra ya elegida (en
 * pantalla, al zoom actual): la celda cuadrada evita que se pierdan etiquetas de nodos cercanos, pero
 * no que dos etiquetas anchas a la misma altura se pisen.
 */
export class UnboundedLabelGrid {
  cellSize = LABEL_GRID_CELL
  private cells = new Map<number, Cell>()

  constructor(private readonly labelWidth?: (key: string) => number) {}

  resizeAndClear(_dimensions: { width: number; height: number }, cellSize: number): void {
    this.cellSize = cellSize
    this.cells = new Map()
  }

  add(key: string, size: number, pos: { x: number; y: number }): void {
    // sin posición válida no hay sitio para la etiqueta
    if (!Number.isFinite(pos.x) || !Number.isFinite(pos.y)) return
    const c = Math.floor(pos.x / this.cellSize)
    const r = Math.floor(pos.y / this.cellSize)
    const k = cellKey(c, r)
    const cand = { key, size, x: pos.x, y: pos.y }
    const cell = this.cells.get(k)
    if (cell) cell.items.push(cand)
    else this.cells.set(k, { c, r, items: [cand] })
  }

  organize(): void {
    for (const cell of this.cells.values()) cell.items.sort(compare)
  }

  getLabelsToDisplay(ratio: number, density: number, viewport?: Viewport): string[] {
    const perCell = Math.ceil(density / ratio / ratio)
    const picked: Candidate[] = []
    const take = (cell: Cell) => {
      for (let i = 0; i < Math.min(perCell, cell.items.length); i++) picked.push(cell.items[i]!)
    }
    if (!viewport) for (const cell of this.cells.values()) take(cell)
    else {
      const c0 = Math.floor(viewport.x1 / this.cellSize)
      const c1 = Math.floor(viewport.x2 / this.cellSize)
      const r0 = Math.floor(viewport.y1 / this.cellSize)
      const r1 = Math.floor(viewport.y2 / this.cellSize)
      // con el zoom muy lejano hay más celdas en la vista que ocupadas: se recorren las ocupadas
      if ((c1 - c0 + 1) * (r1 - r0 + 1) > this.cells.size) {
        for (const cell of this.cells.values()) if (cell.c >= c0 && cell.c <= c1 && cell.r >= r0 && cell.r <= r1) take(cell)
      } else
        for (let r = r0; r <= r1; r++)
          for (let c = c0; c <= c1; c++) {
            const cell = this.cells.get(cellKey(c, r))
            if (cell) take(cell)
          }
    }
    return this.labelWidth ? this.withoutOverlaps(picked, ratio, this.labelWidth) : picked.map((p) => p.key)
  }

  /**
   * Elige de mayor a menor (el orden de sigma) y descarta la etiqueta cuyo rectángulo en pantalla
   * pisa otro ya elegido. Coordenadas de la cámara nula: un píxel de pantalla son `ratio` unidades.
   */
  private withoutOverlaps(picked: Candidate[], ratio: number, width: (key: string) => number): string[] {
    picked.sort(compare)
    const h = LABEL_HEIGHT_PX * ratio
    const bucket = h * 8
    const grid = new Map<number, { x0: number; x1: number; y0: number; y1: number }[]>()
    const out: string[] = []
    for (const p of picked) {
      const rect = { x0: p.x, x1: p.x + (p.size + width(p.key)) * ratio, y0: p.y - h / 2, y1: p.y + h / 2 }
      const bx0 = Math.floor(rect.x0 / bucket)
      const bx1 = Math.floor(rect.x1 / bucket)
      const by0 = Math.floor(rect.y0 / bucket)
      const by1 = Math.floor(rect.y1 / bucket)
      let clash = false
      for (let by = by0; by <= by1 && !clash; by++)
        for (let bx = bx0; bx <= bx1 && !clash; bx++)
          for (const q of grid.get(cellKey(bx, by)) ?? [])
            if (rect.x0 < q.x1 && q.x0 < rect.x1 && rect.y0 < q.y1 && q.y0 < rect.y1) {
              clash = true
              break
            }
      if (clash) continue
      out.push(p.key)
      for (let by = by0; by <= by1; by++)
        for (let bx = bx0; bx <= bx1; bx++) {
          const k = cellKey(bx, by)
          const list = grid.get(k)
          if (list) list.push(rect)
          else grid.set(k, [rect])
        }
    }
    return out
  }
}

interface LabelRendererLike {
  labelGrid?: unknown
  resetLabelGrid?: () => void
}

/**
 * Pone `UnboundedLabelGrid` en el renderizador de etiquetas de sigma 4.1.2 y en cada
 * `resetLabelGrid` (sigma la recrea al vaciar el grafo, que es lo que hace la carga del estado).
 */
export function installUnboundedLabelGrid(sigma: object, labelWidth?: (key: string) => number): void {
  const renderer = (sigma as { labelRenderer?: LabelRendererLike }).labelRenderer
  // si una versión nueva de sigma cambia sus tripas, se nota aquí y no en etiquetas que faltan
  if (!renderer || !renderer.labelGrid || typeof renderer.resetLabelGrid !== 'function')
    throw new Error('sigma: no se encuentra la rejilla de etiquetas')
  const reset = renderer.resetLabelGrid.bind(renderer)
  renderer.resetLabelGrid = () => {
    reset()
    renderer.labelGrid = new UnboundedLabelGrid(labelWidth)
  }
  renderer.labelGrid = new UnboundedLabelGrid(labelWidth)
}
