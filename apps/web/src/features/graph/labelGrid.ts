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
}
interface Viewport {
  x1: number
  y1: number
  x2: number
  y2: number
}

/** El mismo orden que sigma: más grande primero y, a igual tamaño, por clave. */
const compare = (a: Candidate, b: Candidate) => (a.size !== b.size ? b.size - a.size : a.key > b.key ? 1 : -1)

/**
 * Sustituye a la rejilla de etiquetas de sigma 4.1.2, que solo tiene celdas dentro del tamaño del
 * lienzo a zoom 1 (cámara nula). Con `autoRescale: false`, un grafo más grande que la pantalla deja
 * fuera de la rejilla los nodos alejados del centro: sus índices se salen de las filas y columnas y
 * nunca reciben etiqueta, por mucho que se acerque el zoom (verificación de F1, captura 14). Esta
 * rejilla no tiene límites: guarda las celdas por coordenadas.
 */
export class UnboundedLabelGrid {
  cellSize = LABEL_GRID_CELL
  private cells = new Map<string, Candidate[]>()

  resizeAndClear(_dimensions: { width: number; height: number }, cellSize: number): void {
    this.cellSize = cellSize
    this.cells = new Map()
  }

  add(key: string, size: number, pos: { x: number; y: number }): void {
    const k = `${Math.floor(pos.x / this.cellSize)},${Math.floor(pos.y / this.cellSize)}`
    const cell = this.cells.get(k)
    if (cell) cell.push({ key, size })
    else this.cells.set(k, [{ key, size }])
  }

  organize(): void {
    for (const cell of this.cells.values()) cell.sort(compare)
  }

  getLabelsToDisplay(ratio: number, density: number, viewport?: Viewport): string[] {
    const perCell = Math.ceil(density / ratio / ratio)
    const out: string[] = []
    const take = (cell: Candidate[]) => {
      for (let i = 0; i < Math.min(perCell, cell.length); i++) out.push(cell[i]!.key)
    }
    if (!viewport) {
      for (const cell of this.cells.values()) take(cell)
      return out
    }
    const c0 = Math.floor(viewport.x1 / this.cellSize)
    const c1 = Math.floor(viewport.x2 / this.cellSize)
    const r0 = Math.floor(viewport.y1 / this.cellSize)
    const r1 = Math.floor(viewport.y2 / this.cellSize)
    // con el zoom muy lejano hay más celdas en la vista que ocupadas: se recorren las ocupadas
    if ((c1 - c0 + 1) * (r1 - r0 + 1) > this.cells.size) {
      for (const [k, cell] of this.cells) {
        const [c, r] = k.split(',').map(Number) as [number, number]
        if (c >= c0 && c <= c1 && r >= r0 && r <= r1) take(cell)
      }
      return out
    }
    for (let r = r0; r <= r1; r++)
      for (let c = c0; c <= c1; c++) {
        const cell = this.cells.get(`${c},${r}`)
        if (cell) take(cell)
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
export function installUnboundedLabelGrid(sigma: object): void {
  const renderer = (sigma as { labelRenderer?: LabelRendererLike }).labelRenderer
  // si una versión nueva de sigma cambia sus tripas, se nota aquí y no en etiquetas que faltan
  if (!renderer || !renderer.labelGrid || typeof renderer.resetLabelGrid !== 'function')
    throw new Error('sigma: no se encuentra la rejilla de etiquetas')
  const reset = renderer.resetLabelGrid.bind(renderer)
  renderer.resetLabelGrid = () => {
    reset()
    renderer.labelGrid = new UnboundedLabelGrid()
  }
  renderer.labelGrid = new UnboundedLabelGrid()
}
