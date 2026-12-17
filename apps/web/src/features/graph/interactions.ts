import type Sigma from 'sigma'
import { selectInPolygon } from './selectArea'
import { useGraphStore } from './store'
import { SpatialGrid } from './sync/spatial'
import type { Pt } from './sync/spatial'

export type Overlay =
  | { kind: 'rect' | 'link'; x0: number; y0: number; x1: number; y1: number }
  | { kind: 'lasso'; pts: Pt[] }
  | null

const CLICK_SLOP = 3
const LINK_HIT_PX = 18

/**
 * Gestos del lienzo que sigma no trae: rectángulo (Mayús + arrastrar en el fondo), lazo
 * (Alt + arrastrar), Ctrl + clic y enlazar (Mayús + arrastrar de un nodo a otro). La selección se
 * calcula una sola vez, al soltar (F1-06). Devuelve la función que lo desmonta.
 */
export function bindInteractions(sigma: Sigma, setOverlay: (o: Overlay) => void): () => void {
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
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onCancel)
    function onCancel() {
      stop?.()
    }
    stop = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onCancel)
      camera.enabledPanning = true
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
        const poly =
          kind === 'rect'
            ? [start, { x: p.x, y: start.y }, p, { x: start.x, y: p.y }]
            : pts
        const small = kind === 'rect' && Math.abs(p.x - start.x) < CLICK_SLOP && Math.abs(p.y - start.y) < CLICK_SLOP
        if (small || poly.length < 3) return
        store.getState().select(selectInPolygon(graph, poly.map(toGraph)), additive ? 'add' : 'replace')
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
    for (const id of near) {
      if (id === except) continue
      const a = graph.getNodeAttributes(id)
      const d = Math.hypot((a.x as number) - g.x, (a.y as number) - g.y)
      if (d < bestD && d <= r) [best, bestD] = [id, d]
    }
    return best
  }

  function startLink(source: string) {
    const a = graph.getNodeAttributes(source)
    const from = sigma.graphToViewport({ x: a.x as number, y: a.y as number })
    track(
      (p) => setOverlay({ kind: 'link', x0: from.x, y0: from.y, x1: p.x, y1: p.y }),
      (p) => {
        swallowClick()
        const target = nodeAt(p, source)
        if (target) store.getState().linkBetween(source, target)
      },
    )
  }

  const handlers = {
    clickNode: ({ node, event }: { node: string; event: { original: MouseEvent | TouchEvent } }) => {
      if (performance.now() < suppressUntil) return
      const o = event.original as MouseEvent
      store.getState().select([node], o.ctrlKey || o.metaKey ? 'toggle' : 'replace')
    },
    clickStage: ({ event }: { event: { original: MouseEvent | TouchEvent } }) => {
      if (performance.now() < suppressUntil) return
      const o = event.original as MouseEvent
      if (!o.ctrlKey && !o.metaKey) store.getState().select([])
    },
    doubleClickNode: ({ node, event }: { node: string; event: { preventSigmaDefault(): void } }) => {
      event.preventSigmaDefault()
      store.getState().startEdit(node)
    },
    downStage: ({ event }: { event: { original: MouseEvent | TouchEvent } }) => {
      const o = event.original as MouseEvent
      if (!o.shiftKey && !o.altKey) return
      startArea(o.altKey ? 'lasso' : 'rect', rel(o), o.ctrlKey || o.metaKey)
    },
    nodeDragStart: (p: { node: string; allDraggedNodes: string[]; event: { original: MouseEvent | TouchEvent }; preventSigmaDefault(): void }) => {
      if ((p.event.original as MouseEvent).shiftKey) {
        p.preventSigmaDefault()
        startLink(p.node)
        return
      }
      const eng = store.getState().engine
      for (const id of p.allDraggedNodes) eng?.dragging.add(id)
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
