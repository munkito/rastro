import { isCollectionId } from '../collections/layer'
import { openCollection, useCollections } from '../collections/store'
import type { GraphSigma } from './sigmaConfig'
import { selectInPolygon } from './selectArea'
import { useGraphStore } from './store'
import { SpatialGrid } from './sync/spatial'
import type { Pt } from './sync/spatial'

export type Overlay = { kind: 'rect' | 'link'; x0: number; y0: number; x1: number; y1: number } | { kind: 'lasso'; pts: Pt[] } | null

const CLICK_SLOP = 3
const CAPTURE = { capture: true } as const
const LINK_HIT_PX = 18
/** Distancia máxima del clic a la línea de un enlace, en píxeles. */
const EDGE_HIT_PX = 6

/**
 * Gestos del lienzo que sigma no trae: rectángulo (Mayús + arrastrar en el fondo), lazo
 * (Alt + arrastrar), Ctrl + clic y enlazar (Mayús + arrastrar de un nodo a otro). La selección se
 * calcula una sola vez, al soltar (F1-06). Devuelve la función que lo desmonta.
 */
export function bindInteractions(sigma: GraphSigma, setOverlay: (o: Overlay) => void): () => void {
  const store = useGraphStore
  const container = sigma.getContainer()
  const camera = sigma.getCamera()
  const graph = sigma.getGraph()
  let suppressUntil = 0
  let stop: (() => void) | null = null

  const rel = (e: MouseEvent): Pt => {
    const r = container.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }
  const toGraph = (p: Pt) => sigma.viewportToGraph(p)
  const swallowClick = () => {
    suppressUntil = performance.now() + 150
  }

  function track(move: (p: Pt) => void, up: (p: Pt, e: PointerEvent) => void) {
    const onMove = (e: PointerEvent) => move(rel(e))
    const onUp = (e: PointerEvent) => {
      const p = rel(e)
      stop?.()
      up(p, e)
    }
    // Sigma 4 llama a `stopPropagation` en el `pointermove` de `document` mientras arrastra: en
    // `window` y en fase de burbuja solo llegaría 1 de cada 7. Con `capture` se ve todo.
    window.addEventListener('pointermove', onMove, CAPTURE)
    window.addEventListener('pointerup', onUp, CAPTURE)
    window.addEventListener('pointercancel', onCancel, CAPTURE)
    function onCancel() {
      stop?.()
    }
    stop = () => {
      window.removeEventListener('pointermove', onMove, CAPTURE)
      window.removeEventListener('pointerup', onUp, CAPTURE)
      window.removeEventListener('pointercancel', onCancel, CAPTURE)
      // Al soltar, sigma lanza una inercia calculada con el estado previo de la cámara, que aquí está
      // obsoleto (no se movió): empujaría la vista. Se reactiva el pan tras su `mouseup` y se corta esa animación.
      setTimeout(() => {
        camera.cancelAnimation()
        camera.enabledPanning = true
      }, 0)
      setOverlay(null)
      stop = null
    }
  }

  function startArea(kind: 'rect' | 'lasso', start: Pt, additive: boolean) {
    camera.enabledPanning = false
    const pts: Pt[] = [start]
    track(
      (p) => {
        if (kind === 'rect') setOverlay({ kind: 'rect', x0: start.x, y0: start.y, x1: p.x, y1: p.y })
        else {
          const last = pts[pts.length - 1]!
          if (Math.hypot(p.x - last.x, p.y - last.y) >= 3 && pts.length < 4000) pts.push(p)
          setOverlay({ kind: 'lasso', pts: [...pts] })
        }
      },
      (p) => {
        swallowClick()
        const poly = kind === 'rect' ? [start, { x: p.x, y: start.y }, p, { x: start.x, y: p.y }] : pts
        const small = kind === 'rect' && Math.abs(p.x - start.x) < CLICK_SLOP && Math.abs(p.y - start.y) < CLICK_SLOP
        if (small || poly.length < 3) return
        // lo que está dentro de una colección no se selecciona por área: la abriría sin querer
        const inCol = useCollections.getState().applied.members
        const ids = selectInPolygon(graph, poly.map(toGraph)).filter((id) => !isCollectionId(id) && !inCol.has(id))
        store.getState().select(ids, additive ? 'add' : 'replace')
      },
    )
  }

  /** Nodo bajo el cursor: el más cercano dentro del radio de acierto. */
  function nodeAt(p: Pt, except: string): string | null {
    const g = toGraph(p)
    const edge = toGraph({ x: p.x + LINK_HIT_PX, y: p.y })
    const r = Math.abs(edge.x - g.x)
    const pts: { id: string; x: number; y: number }[] = []
    graph.forEachNode((id, a) => pts.push({ id, x: a.x as number, y: a.y as number }))
    const near = new SpatialGrid(pts).queryRect(g.x - r, g.y - r, g.x + r, g.y + r)
    let best: string | null = null
    let bestD = Infinity
    const inCol = useCollections.getState().applied.members
    for (const id of near) {
      // una colección no es una entidad: no se enlaza; sus miembros no se ven
      if (id === except || isCollectionId(id) || inCol.has(id)) continue
      const a = graph.getNodeAttributes(id)
      const d = Math.hypot((a.x as number) - g.x, (a.y as number) - g.y)
      if (d < bestD && d <= r) [best, bestD] = [id, d]
    }
    return best
  }

  /** Enlace más cercano al clic (a menos de EDGE_HIT_PX); recorre los enlaces una vez, solo al hacer clic. */
  function edgeAt(p: Pt): string | null {
    const g = toGraph(p)
    const r = Math.abs(toGraph({ x: p.x + EDGE_HIT_PX, y: p.y }).x - g.x)
    let best: string | null = null
    let bestD = r
    graph.forEachEdge((id, _a, s, t, sa, ta) => {
      if (s === t) return
      const ax = sa.x as number
      const ay = sa.y as number
      const bx = ta.x as number
      const by = ta.y as number
      if (g.x < Math.min(ax, bx) - r || g.x > Math.max(ax, bx) + r || g.y < Math.min(ay, by) - r || g.y > Math.max(ay, by) + r) return
      const d = distToSegment(g.x, g.y, ax, ay, bx, by)
      if (d <= bestD) [best, bestD] = [id, d]
    })
    return best
  }

  function startLink(source: string) {
    const a = graph.getNodeAttributes(source)
    const from = sigma.graphToViewport({ x: a.x as number, y: a.y as number })
    camera.enabledPanning = false
    track(
      (p) => setOverlay({ kind: 'link', x0: from.x, y0: from.y, x1: p.x, y1: p.y }),
      (p) => {
        swallowClick()
        const target = nodeAt(p, source)
        if (target) store.getState().linkBetween(source, target)
      },
    )
  }

  /** Nodo del último clic: el doble clic solo cuenta si la segunda pulsación cae sobre el mismo nodo. */
  let lastClicked: string | null = null
  const handlers = {
    clickNode: ({ node, event }: { node: string; event: { original: MouseEvent | TouchEvent } }) => {
      if (performance.now() < suppressUntil) return
      if (isCollectionId(node)) {
        lastClicked = null
        store.getState().select([])
        return openCollection(node)
      }
      lastClicked = node
      const o = event.original as MouseEvent
      store.getState().select([node], o.ctrlKey || o.metaKey ? 'toggle' : 'replace')
    },
    clickStage: ({ event }: { event: { original: MouseEvent | TouchEvent } }) => {
      if (performance.now() < suppressUntil) return
      const o = event.original as MouseEvent
      const additive = o.ctrlKey || o.metaKey
      const p = rel(o)
      const link = edgeAt(p)
      if (link) store.getState().selectLinks([link], additive ? 'toggle' : 'replace')
      else if (!additive) store.getState().select([])
    },
    doubleClickNode: ({ node, event }: { node: string; event: { original?: MouseEvent | TouchEvent; preventSigmaDefault(): void } }) => {
      event.preventSigmaDefault()
      if (isCollectionId(node)) return void openCollection(node)
      if (node === lastClicked) store.getState().startEdit(node)
      else {
        // dos clics rápidos en nodos distintos: es un clic más, y con Ctrl suma a la selección
        const o = event.original as MouseEvent | undefined
        store.getState().select([node], o?.ctrlKey || o?.metaKey ? 'toggle' : 'replace')
      }
      lastClicked = null
    },
    // Sigma cuenta el soltar de un arrastre como un clic más: un clic y un arrastre seguidos sumarían
    // un «doble clic» y acercarían la vista. Tras un gesto nuestro no se acerca.
    doubleClickStage: ({ event }: { event: { preventSigmaDefault(): void } }) => {
      if (performance.now() < suppressUntil) event.preventSigmaDefault()
    },
    downStage: ({ event }: { event: { original: MouseEvent | TouchEvent } }) => {
      const o = event.original as MouseEvent
      lastClicked = null
      // En táctil no hay Mayús: el «Modo selección» de la barra convierte el arrastre en rectángulo.
      const area = o.shiftKey || o.altKey || store.getState().selectMode
      if (!area) return
      startArea(o.altKey ? 'lasso' : 'rect', rel(o), o.ctrlKey || o.metaKey)
    },
    nodeDragStart: (p: {
      node: string
      allDraggedNodes: string[]
      event: { original: MouseEvent | TouchEvent }
      preventSigmaDefault(): void
    }) => {
      // la colección se coloca sola en el centro de sus miembros: no se arrastra
      if (isCollectionId(p.node)) return void p.preventSigmaDefault()
      if ((p.event.original as MouseEvent).shiftKey) {
        p.preventSigmaDefault()
        startLink(p.node)
        return
      }
      const eng = store.getState().engine
      for (const id of p.allDraggedNodes) if (!eng?.model.entities.get(id)?.pinned) eng?.dragging.add(id)
    },
    nodeDragEnd: (p: { allDraggedNodes: string[] }) => {
      swallowClick()
      store.getState().engine?.endDrag(p.allDraggedNodes)
    },
  }
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  type Loose = (p: any) => void
  for (const [name, fn] of Object.entries(handlers)) sigma.on(name as 'clickNode', fn as Loose)

  return () => {
    stop?.()
    for (const [name, fn] of Object.entries(handlers)) sigma.off(name as 'clickNode', fn as Loose)
  }
}

/** Distancia de un punto a un segmento. */
export function distToSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax
  const dy = by - ay
  const len2 = dx * dx + dy * dy
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}
