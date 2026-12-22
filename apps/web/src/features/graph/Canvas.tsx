import { useEffect, useRef, useState } from 'react'
import type { MutableRefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { useTheme } from '@/app/theme'
import { cn } from '@/ui/cn'
import { setActiveSigma } from './activeSigma'
import { installE2eHook } from './e2eHook'
import { bindInteractions } from './interactions'
import type { Overlay } from './interactions'
import { nearestInDirection } from './navigate'
import type { Dir } from './navigate'
import { NodeEditor } from './NodeEditor'
import { OverlayView } from './OverlayView'
import { createSigma, stylesFor, type GraphSigma } from './sigmaConfig'
import { useViewStates } from '../analysis/useViewStates'
import { isCollectionId } from '../collections/layer'
import { openCollection } from '../collections/store'
import { useCollectionStates } from '../collections/useCollectionStates'
import { boxWidth, NODE_BOX } from '@/features/analysis/layouts'
import { fitBox, type Placed } from '@/features/analysis/labelFit'
import type { ThemeName } from './sigmaConfig'
import { useGraphStore } from './store'
import type { Pt } from './sync/spatial'
import { trackViewMoves } from './viewMoves'

export interface CanvasApi {
  zoomIn(): void
  zoomOut(): void
  fit(): void
  /** Centra la vista en esas entidades (una: sin cambiar el zoom; varias: encuadra el conjunto). */
  focus(ids: string[]): void
  /** Centro de la vista en coordenadas del grafo. */
  center(): Pt
  fromClient(clientX: number, clientY: number): Pt
  /** Entidad vecina más cercana en esa dirección (o la más cercana al centro si no hay origen). */
  neighbor(from: string | null, dir: Dir): string | null
  /** Mueve la vista solo si la entidad queda fuera de ella. */
  reveal(id: string): void
  /** Posición de la entidad en la ventana (coordenadas de cliente), para anclar un menú. */
  clientOf?(id: string): Pt | null
}

/** Cámara por defecto: con 1 unidad = 1 px, el origen del grafo cae en el centro de la vista. */
const HOME = { x: 0.5, y: 0.5, ratio: 1 } as const

/** Isla de sigma: el grafo de graphology vive en el store y sigma solo lo dibuja. */
export function Canvas({
  apiRef,
  onNodeMenu,
}: {
  apiRef: MutableRefObject<CanvasApi | null>
  /** Clic derecho en una entidad: menú de transforms de la selección (F2-03). */
  onNodeMenu?: (ids: string[], at: Pt) => void
}) {
  const { t } = useTranslation()
  const theme = useTheme((s) => s.theme)
  const graph = useGraphStore((s) => s.graph)
  const readOnly = useGraphStore((s) => s.readOnly)
  const selection = useGraphStore((s) => s.selection)
  const linkSel = useGraphStore((s) => s.linkSel)
  const editing = useGraphStore((s) => s.editing)
  const selectMode = useGraphStore((s) => s.selectMode)
  const anchor = useGraphStore((s) => s.anchor)
  const wrap = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const sigmaRef = useRef<GraphSigma | null>(null)
  /** Tema con el que están los estilos de sigma ahora. */
  const applied = useRef<ThemeName | null>(null)
  const lit = useRef<string[]>([])
  const litEdges = useRef<string[]>([])
  const [overlay, setOverlay] = useState<Overlay>(null)
  const [, force] = useState(0)
  const menuRef = useRef(onNodeMenu)
  menuRef.current = onNodeMenu

  useEffect(() => {
    const el = box.current
    if (!el) return
    performance.mark('rastro:canvas') // fases de la apertura: las lee e2e/bench-50k.mjs
    applied.current = useTheme.getState().theme
    const sigma = createSigma(el, graph, applied.current, {
      draggable: !readOnly,
      draggedNodes: (n) => {
        if (isCollectionId(n)) return []
        const sel = useGraphStore.getState().selection.filter((id) => graph.hasNode(id))
        return sel.includes(n) ? sel : [n]
      },
      // una entidad fijada no se arrastra (F1-06): el almacén lo decide y avisa
      setPosition: (n, p) => void useGraphStore.getState().moveNode(n, p.x, p.y),
    })
    sigmaRef.current = sigma
    setActiveSigma(sigma)
    performance.mark('rastro:sigma')
    // vista movida a mano (rueda, arrastre del fondo, botones de zoom, teclado): las machines ya no reencuadran solas
    const moved = () => {
      if (!useGraphStore.getState().viewMoved) useGraphStore.setState({ viewMoved: true })
    }
    const frame = (b: Box, duration: number) => {
      const { width, height } = sigma.getDimensions()
      const mid = sigma.graphToFramedGraph({ x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2 })
      const spread = Math.max((b.x1 - b.x0) / width, (b.y1 - b.y0) / height)
      // un solo punto (extensión 0) no se acerca al máximo: se queda a escala 1
      const ratio = spread === 0 ? 1 : Math.min(20, Math.max(0.05, spread * FIT_MARGIN, 0.25))
      void sigma.getCamera().animate({ x: mid.x, y: mid.y, ratio }, { duration })
    }
    let fitted: { x: number; y: number; ratio: number } | null = null
    /** `duration` > 0: con transición (lo pedido desde fuera, como tras importar); si no, al instante. */
    const fit = (duration = 0) => {
      if (useGraphStore.getState().viewMoved) useGraphStore.setState({ viewMoved: false })
      const pts: Placed[] = []
      // lo que no se ve (oculto, dentro de una colección) no cuenta para encuadrar
      sigma.getGraph().forEachNode((id, a) => {
        const s = sigma.getNodeState(id)
        if (!s.isHidden && !s.isCollapsed) pts.push({ x: a.x as number, y: a.y as number, label: String(a.label ?? '') })
      })
      if (!pts.length) return void sigma.getCamera().setState(HOME)
      // la misma cuenta que usan las distribuciones para dejar sitio a las etiquetas, sin contar la franja
      // de abajo que ocupan los avisos del análisis (si no, tapan nodos del propio camino)
      const dims = sigma.getDimensions()
      const inset = statusInset(el)
      const f = fitBox(pts, { width: dims.width, height: Math.max(dims.height - inset, dims.height / 2) })
      const mid = sigma.graphToFramedGraph({ x: f.cx, y: f.cy - (inset / 2) * f.ratio })
      const to = { x: mid.x, y: mid.y, ratio: f.ratio, angle: 0 }
      if (duration > 0) {
        fitted = { x: to.x, y: to.y, ratio: to.ratio }
        void sigma.getCamera().animate(to, { duration })
      } else {
        sigma.getCamera().setState(to)
        fitted = sigma.getCamera().getState()
      }
    }
    // Con el grafo vacío sigma no tiene con qué normalizar y `viewportToGraph` es degenerado:
    // se resuelve a mano (1 px = 1 unidad, origen en el centro, y hacia arriba, cámara a escala 1).
    const empty = () => graph.order === 0
    const center = (): Pt => {
      const { width, height } = sigma.getDimensions()
      return empty() ? { x: 0, y: 0 } : sigma.viewportToGraph({ x: width / 2, y: height / 2 })
    }
    const fromClient = (cx: number, cy: number): Pt => {
      const r = el.getBoundingClientRect()
      const px = cx - r.left
      const py = cy - r.top
      if (!empty()) return sigma.viewportToGraph({ x: px, y: py })
      sigma.getCamera().setState(HOME)
      const { width, height } = sigma.getDimensions()
      // el eje y de sigma sube: la pantalla baja (medido con los E2E sobre el navegador real)
      return { x: px - width / 2, y: height / 2 - py }
    }
    const screenPoints = function* () {
      for (const id of graph.nodes()) {
        const a = graph.getNodeAttributes(id)
        const p = sigma.graphToViewport({ x: a.x as number, y: a.y as number })
        yield { id, x: p.x, y: p.y }
      }
    }
    const neighbor = (from: string | null, dir: Dir): string | null => {
      const { width, height } = sigma.getDimensions()
      const origin =
        from && graph.hasNode(from)
          ? sigma.graphToViewport({ x: graph.getNodeAttribute(from, 'x') as number, y: graph.getNodeAttribute(from, 'y') as number })
          : null
      return nearestInDirection(screenPoints(), origin && from ? { id: from, ...origin } : null, dir, { x: width / 2, y: height / 2 })
    }
    const reveal = (id: string) => {
      if (!graph.hasNode(id)) return
      const { width, height } = sigma.getDimensions()
      const p = sigma.graphToViewport({ x: graph.getNodeAttribute(id, 'x') as number, y: graph.getNodeAttribute(id, 'y') as number })
      const m = 40
      // recorrer con el teclado hasta salirse de la vista la mueve: cuenta como movida a mano
      if (p.x < m || p.y < m || p.x > width - m || p.y > height - m) {
        moved()
        focus([id])
      }
    }
    const focus = (ids: string[]) => {
      const b = bounds(sigma, ids)
      if (!b) return
      // con movimiento reducido el salto es instantáneo (DESIGN_SYSTEM §6)
      const duration = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0 : 300
      if (ids.length === 1) {
        const mid = sigma.graphToFramedGraph({ x: b.x0, y: b.y0 })
        void sigma.getCamera().animate({ x: mid.x, y: mid.y }, { duration })
      } else frame(b, duration)
    }
    const clientOf = (id: string): Pt | null => {
      if (!graph.hasNode(id)) return null
      const p = sigma.graphToViewport({ x: graph.getNodeAttribute(id, 'x') as number, y: graph.getNodeAttribute(id, 'y') as number })
      const r = el.getBoundingClientRect()
      return { x: r.left + p.x, y: r.top + p.y }
    }
    // clic derecho en una entidad: si no estaba seleccionada, pasa a ser la selección
    sigma.on('rightClickNode', ({ node, event }) => {
      event.preventSigmaDefault()
      if (isCollectionId(node)) return void openCollection(node)
      const st = useGraphStore.getState()
      const ids = st.selection.includes(node) ? st.selection : [node]
      if (!st.selection.includes(node)) st.select([node])
      const orig = event.original as MouseEvent
      menuRef.current?.(ids, { x: orig.clientX, y: orig.clientY })
    })
    fit()
    const untrack = trackViewMoves(el, sigma.getCamera(), moved)
    apiRef.current = {
      zoomIn: () => {
        moved()
        void sigma.getCamera().zoomIn({ duration: 180 })
      },
      zoomOut: () => {
        moved()
        void sigma.getCamera().zoomOut({ duration: 180 })
      },
      fit,
      focus,
      center,
      fromClient,
      neighbor,
      reveal,
      clientOf,
    }
    // un pegado que se apartó para no tapar entidades se encuadra (está en el grafo como provisional)
    const unfocus = useGraphStore.subscribe((s, prev) => {
      if (s.focusRequest && s.focusRequest !== prev.focusRequest) focus(s.focusRequest.ids.filter((id) => graph.hasNode(id)))
    })
    const unfit = useGraphStore.subscribe((s, prev) => {
      if (s.fitRequest === prev.fitRequest) return
      fit(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0 : 300)
    })
    // resultados nuevos de un transform: resaltado de 600 ms (sin él con movimiento reducido)
    const timers = new Set<ReturnType<typeof setTimeout>>()
    const unpulse = useGraphStore.subscribe((s, prev) => {
      if (!s.pulse || s.pulse === prev.pulse) return
      if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
      const ids = s.pulse.ids.filter((id) => graph.hasNode(id) && !s.selection.includes(id))
      if (!ids.length) return
      sigma.setNodesState(ids, { isHighlighted: true })
      const timer = setTimeout(() => {
        timers.delete(timer)
        const sel = new Set(useGraphStore.getState().selection)
        const off = ids.filter((id) => graph.hasNode(id) && !sel.has(id))
        if (off.length) sigma.setNodesState(off, { isHighlighted: false })
      }, PULSE_MS)
      timers.add(timer)
    })
    const unbind = bindInteractions(sigma, setOverlay)
    const unprobe = installE2eHook(sigma)
    // Tras `resize` hay que pedir un dibujo: sin él el lienzo se queda en blanco al abrir la lista.
    const ro = new ResizeObserver(() => {
      // al salir de la página (o al ocultarse) el contenedor se queda a 0: sigma lanzaría «Container has no width»
      if (!el.isConnected || el.offsetWidth === 0 || el.offsetHeight === 0) return
      // si la vista seguía encuadrada (no se ha movido a mano), se vuelve a encuadrar al cambiar el ancho
      const c = sigma.getCamera().getState()
      const stillFitted = fitted !== null && c.x === fitted.x && c.y === fitted.y && c.ratio === fitted.ratio
      sigma.resize()
      if (stillFitted) fit()
      sigma.scheduleRender()
    })
    ro.observe(el)
    force((n) => n + 1)
    return () => {
      untrack()
      unfocus()
      unfit()
      unpulse()
      timers.forEach(clearTimeout)
      unbind()
      unprobe()
      ro.disconnect()
      setActiveSigma(null)
      sigma.kill()
      sigmaRef.current = null
      apiRef.current = null
      lit.current = []
    }
  }, [graph, readOnly, apiRef])

  // Tema: un solo setStyles al cambiar, nunca durante un zoom (ADR 0003). Al montar, sigma ya se
  // creó con el tema actual: repetirlo reprocesaría los 150.000 elementos (≈ 1 s con 50.000 nodos).
  useEffect(() => {
    if (!sigmaRef.current || applied.current === theme) return
    applied.current = theme
    sigmaRef.current.setStyles(stylesFor(theme))
  }, [theme])

  // Oculto y marcado de F3a: estados `isHidden` e `isMarked`.
  useViewStates(sigmaRef, graph)
  useCollectionStates(sigmaRef, graph)

  // Selección: solo se tocan los nodos que cambian.
  useEffect(() => {
    const s = sigmaRef.current
    if (!s) return
    const prev = lit.current.filter((id) => graph.hasNode(id))
    if (prev.length) s.setNodesState(prev, { isHighlighted: false })
    const next = selection.filter((id) => graph.hasNode(id))
    if (next.length) s.setNodesState(next, { isHighlighted: true })
    lit.current = next
  }, [selection, graph])

  // Enlaces seleccionados: estado `isHighlighted` solo en los que cambian.
  useEffect(() => {
    const s = sigmaRef.current
    if (!s) return
    const prev = litEdges.current.filter((id) => graph.hasEdge(id))
    if (prev.length) s.setEdgesState(prev, { isHighlighted: false })
    const next = linkSel.filter((id) => graph.hasEdge(id))
    if (next.length) s.setEdgesState(next, { isHighlighted: true })
    litEdges.current = next
  }, [linkSel, graph])

  const s = sigmaRef.current
  const editNode = editing && s && graph.hasNode(editing) ? graph.getNodeAttributes(editing) : null
  const editPos = editNode && s ? s.graphToViewport({ x: editNode.x as number, y: editNode.y as number }) : null
  return (
    <div
      ref={wrap}
      tabIndex={0}
      role="application"
      aria-label={t('graph.canvas')}
      aria-describedby="graph-canvas-hint"
      data-graph-canvas
      onPointerDown={() => wrap.current?.focus({ preventScroll: true })}
      onContextMenu={(e) => e.preventDefault()}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes('application/x-rastro-type')) e.preventDefault()
      }}
      onDrop={(e) => {
        const type = e.dataTransfer.getData('application/x-rastro-type')
        if (!type || !apiRef.current) return
        e.preventDefault()
        const p = apiRef.current.fromClient(e.clientX, e.clientY)
        useGraphStore.getState().create(type, p.x, p.y)
      }}
      className={cn(
        'relative h-full w-full touch-none overflow-hidden bg-canvas outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
        selectMode && 'cursor-crosshair',
      )}
    >
      <div ref={box} className="absolute inset-0" />
      <OverlayView o={overlay} />
      {editNode && editPos && (
        <NodeEditor
          key={editing}
          initial={editNode.label as string}
          x={editPos.x}
          y={editPos.y}
          mono
          onDone={(v) => {
            if (v === null) useGraphStore.getState().startEdit(null)
            else useGraphStore.getState().setValue(editing!, v)
            wrap.current?.focus({ preventScroll: true })
          }}
        />
      )}
      <p role="status" className="sr-only">
        {anchor && graph.hasNode(anchor) ? t('graph.status.active', { value: graph.getNodeAttribute(anchor, 'label') as string }) : ''}
      </p>
      <p id="graph-canvas-hint" className="sr-only">
        {t('graph.canvas_hint')}
      </p>
    </div>
  )
}

/** Alto de lo que flota abajo sobre el lienzo (avisos del análisis, leyenda del viewlet), con su margen. */
function statusInset(canvas: HTMLElement): number {
  let h = 0
  // el lienzo y sus avisos cuelgan del mismo contenedor (GraphPage), marcado con data-canvas-area
  const area = canvas.closest('[data-canvas-area]') ?? canvas.parentElement
  for (const el of area?.querySelectorAll('[data-canvas-overlay]') ?? []) h = Math.max(h, el.getBoundingClientRect().height)
  return h > 0 ? h + 24 : 0
}

const PULSE_MS = 600

/** Margen del «ver todo»: el conjunto ocupa ≈ 87 % de la vista. */
const FIT_MARGIN = 1.15

interface Box {
  x0: number
  y0: number
  x1: number
  y1: number
}

/** Caja que contiene los nodos (todos, o solo `ids`); `null` si no hay ninguno. */
function bounds(sigma: GraphSigma, ids?: string[]): Box | null {
  const g = sigma.getGraph()
  const b: Box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity }
  let n = 0
  const add = (a: Record<string, unknown>) => {
    b.x0 = Math.min(b.x0, a.x as number)
    b.y0 = Math.min(b.y0, a.y as number)
    // la etiqueta va a la derecha del icono: que no quede cortada al encuadrar
    b.x1 = Math.max(b.x1, (a.x as number) + boxWidth(String(a.label ?? '')) - NODE_BOX / 2)
    b.y1 = Math.max(b.y1, a.y as number)
    n++
  }
  if (ids) {
    for (const id of ids) if (g.hasNode(id)) add(g.getNodeAttributes(id))
  } else
    g.forEachNode((id, a) => {
      const s = sigma.getNodeState(id)
      if (!s.isHidden && !s.isCollapsed) add(a)
    })
  return n ? b : null
}
