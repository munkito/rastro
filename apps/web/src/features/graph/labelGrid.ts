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

/** Cómo encoge sigma el icono al alejar (`zoomToSizeRatioFunction`); la rejilla y sigma usan la misma. */
export const zoomToSizeRatio = (ratio: number) => Math.sqrt(ratio)
/** Radio del icono en pantalla a la escala `ratio`, como lo dibuja sigma (`itemSizesReference: 'screen'`). */
const renderedPx = (size: number, ratio: number) => size / zoomToSizeRatio(ratio)
/** Por encima de tantos nodos a la vista, los iconos no se tratan como obstáculos (coste por fotograma). */
export const ICON_OBSTACLES_MAX = 5000
const LABEL_PAD_PX = 3
/**
 * Nivel de detalle lejano (F3b-B6): con más nodos que esto a la vista no se buscan etiquetas, salvo las resaltadas.
 * De tan lejos casi ninguna cabe, y buscarles sitio costaba 100 ms por fotograma con 50.000 (12 fps). Fijado con
 * `e2e/bench-fps.mjs`.
 */
export const LABELS_MAX_IN_VIEW = 4000
const LABEL_CANDIDATES_FACTOR = 6
/** Tope por celda (50.000 nodos de cerca: no ordenar y comprobar cientos por celda en cada fotograma). */
const LABEL_CANDIDATES_MAX = 60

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

  constructor(
    private readonly labelWidth?: (key: string) => number,
    /** Nodos que eligen primero y aunque su celda ya tenga etiqueta (los resaltados del análisis). */
    /** Conjunto de los que eligen primero (los resaltados), leído una vez por cálculo; null si no hay. */
    private readonly priority?: () => ReadonlySet<string> | null,
  ) {}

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
    // con la comprobación de solapes, la densidad deja de ser el filtro: se ofrecen más por celda
    // y decide si caben (sin ella, una columna de nodos juntos se quedaba con una sola etiqueta)
    const base = Math.ceil(density / ratio / ratio)
    const perCell = this.labelWidth ? Math.min(base * LABEL_CANDIDATES_FACTOR, Math.max(base, LABEL_CANDIDATES_MAX)) : base
    const picked: Candidate[] = []
    const inView: Candidate[] = []
    const first = this.priority?.() ?? null
    let seen = 0
    const take = (cell: Cell) => {
      seen += cell.items.length
      for (let i = 0; i < cell.items.length; i++) {
        const it = cell.items[i]!
        // por encima del tope no se usan como obstáculos: no hace falta acumularlos (50.000 por fotograma)
        if (inView.length <= ICON_OBSTACLES_MAX) inView.push(it)
        if (i < perCell || first?.has(it.key)) picked.push(it)
      }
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
    // de lejos, solo lo resaltado (un camino, una búsqueda) lleva etiqueta
    if (seen > LABELS_MAX_IN_VIEW) {
      const only = first ? picked.filter((p) => first.has(p.key)) : []
      return this.labelWidth && only.length ? this.withoutOverlaps(only, [], ratio, this.labelWidth, first) : only.map((p) => p.key)
    }
    return this.labelWidth ? this.withoutOverlaps(picked, inView, ratio, this.labelWidth, first) : picked.map((p) => p.key)
  }

  /**
   * Elige de mayor a menor (el orden de sigma) y descarta la etiqueta cuyo rectángulo en pantalla
   * pisa otro ya elegido. Coordenadas de la cámara nula: un píxel de pantalla son `ratio` unidades.
   */
  private withoutOverlaps(
    picked: Candidate[],
    inView: Candidate[],
    ratio: number,
    width: (key: string) => number,
    first: ReadonlySet<string> | null,
  ): string[] {
    picked.sort(first ? (a, b) => Number(first.has(b.key)) - Number(first.has(a.key)) || compare(a, b) : compare)
    const h = LABEL_HEIGHT_PX * ratio
    const bucket = h * 8
    const grid = new Map<number, { x0: number; x1: number; y0: number; y1: number; key?: string }[]>()
    // lo resaltado manda: su etiqueta puede tapar el icono de un nodo normal, pero no el de otro resaltado
    const wins = (p: Candidate, iconKey: string | undefined) => iconKey !== undefined && !!first?.has(p.key) && !first.has(iconKey)
    const put = (rect: { x0: number; x1: number; y0: number; y1: number; key?: string }) => {
      for (let by = Math.floor(rect.y0 / bucket); by <= Math.floor(rect.y1 / bucket); by++)
        for (let bx = Math.floor(rect.x0 / bucket); bx <= Math.floor(rect.x1 / bucket); bx++) {
          const k = cellKey(bx, by)
          const list = grid.get(k)
          if (list) list.push(rect)
          else grid.set(k, [rect])
        }
    }
    // los iconos de lo que está a la vista también son obstáculos: una etiqueta no tapa otro nodo
    // (con muchísimos nodos a la vista el zoom ya es tan lejano que apenas hay etiquetas: se omite)
    if (inView.length <= ICON_OBSTACLES_MAX)
      for (const q of inView) {
        const r = renderedPx(q.size, ratio) * ratio
        put({ x0: q.x - r, x1: q.x + r, y0: q.y - r, y1: q.y + r, key: q.key })
      }
    const out: string[] = []
    for (const p of picked) {
      // 3 px de aire alrededor: que una etiqueta no quede pegada a un icono vecino
      const pad = LABEL_PAD_PX * ratio
      const rect = {
        x0: p.x,
        x1: p.x + (renderedPx(p.size, ratio) + width(p.key)) * ratio + pad,
        y0: p.y - h / 2 - pad,
        y1: p.y + h / 2 + pad,
      }
      const bx0 = Math.floor(rect.x0 / bucket)
      const bx1 = Math.floor(rect.x1 / bucket)
      const by0 = Math.floor(rect.y0 / bucket)
      const by1 = Math.floor(rect.y1 / bucket)
      let clash = false
      for (let by = by0; by <= by1 && !clash; by++)
        for (let bx = bx0; bx <= bx1 && !clash; bx++)
          for (const q of grid.get(cellKey(bx, by)) ?? [])
            if (q.key !== p.key && !wins(p, q.key) && rect.x0 < q.x1 && q.x0 < rect.x1 && rect.y0 < q.y1 && q.y0 < rect.y1) {
              clash = true
              break
            }
      // lo resaltado (un camino) lleva siempre etiqueta; sí cuenta como obstáculo para lo demás
      if (clash && !first?.has(p.key)) continue
      out.push(p.key)
      put(rect)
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
export function installUnboundedLabelGrid(
  sigma: object,
  labelWidth?: (key: string) => number,
  priority?: () => ReadonlySet<string> | null,
): void {
  const renderer = (sigma as { labelRenderer?: LabelRendererLike }).labelRenderer
  // si una versión nueva de sigma cambia sus tripas, se nota aquí y no en etiquetas que faltan
  if (!renderer || !renderer.labelGrid || typeof renderer.resetLabelGrid !== 'function')
    throw new Error('sigma: no se encuentra la rejilla de etiquetas')
  const reset = renderer.resetLabelGrid.bind(renderer)
  renderer.resetLabelGrid = () => {
    reset()
    renderer.labelGrid = new UnboundedLabelGrid(labelWidth, priority)
  }
  renderer.labelGrid = new UnboundedLabelGrid(labelWidth, priority)
}
