import { useEffect, useRef, useState } from 'react'
import type { MutableRefObject } from 'react'
import { useTranslation } from 'react-i18next'
import type Sigma from 'sigma'
import { useTheme } from '@/app/theme'
import { bindInteractions } from './interactions'
import type { Overlay } from './interactions'
import { NodeEditor } from './NodeEditor'
import { OverlayView } from './OverlayView'
import { createSigma, stylesFor } from './sigmaConfig'
import { useGraphStore } from './store'
import type { Pt } from './sync/spatial'

export interface CanvasApi {
  zoomIn(): void
  zoomOut(): void
  fit(): void
  /** Centra la vista en esas entidades (una: sin cambiar el zoom; varias: encuadra el conjunto). */
  focus(ids: string[]): void
  /** Centro de la vista en coordenadas del grafo. */
  center(): Pt
  fromClient(clientX: number, clientY: number): Pt
}

/** Isla de sigma: el grafo de graphology vive en el store y sigma solo lo dibuja. */
export function Canvas({ apiRef }: { apiRef: MutableRefObject<CanvasApi | null> }) {
  const { t } = useTranslation()
  const theme = useTheme((s) => s.theme)
  const graph = useGraphStore((s) => s.graph)
  const readOnly = useGraphStore((s) => s.readOnly)
  const selection = useGraphStore((s) => s.selection)
  const linkSel = useGraphStore((s) => s.linkSel)
  const editing = useGraphStore((s) => s.editing)
  const wrap = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const sigmaRef = useRef<Sigma | null>(null)
  const lit = useRef<string[]>([])
  const litEdges = useRef<string[]>([])
  const [overlay, setOverlay] = useState<Overlay>(null)
  const [, force] = useState(0)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const sigma = createSigma(el, graph, useTheme.getState().theme, {
      draggable: !readOnly,
      draggedNodes: (n) => {
        const sel = useGraphStore.getState().selection.filter((id) => graph.hasNode(id))
        return sel.includes(n) ? sel : [n]
      },
      // una entidad fijada no se arrastra (F1-06): el almacén lo decide y avisa
      setPosition: (n, p) => void useGraphStore.getState().moveNode(n, p.x, p.y),
    })
    sigmaRef.current = sigma
    const frame = (b: Box, duration: number) => {
      const { width, height } = sigma.getDimensions()
      const mid = sigma.graphToFramedGraph({ x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2 })
      const ratio = Math.min(20, Math.max(0.05, Math.max((b.x1 - b.x0) / width, (b.y1 - b.y0) / height) * 2.2, 0.25))
      void sigma.getCamera().animate({ x: mid.x, y: mid.y, ratio }, { duration })
    }
    const fit = () => {
      const b = bounds(sigma)
      if (!b) return void sigma.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1 })
      frame(b, 0)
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
    fit()
    apiRef.current = {
      zoomIn: () => void sigma.getCamera().zoomIn({ duration: 180 }),
      zoomOut: () => void sigma.getCamera().zoomOut({ duration: 180 }),
      fit,
      focus,
      center: () => sigma.viewportToGraph({ x: sigma.getDimensions().width / 2, y: sigma.getDimensions().height / 2 }),
      fromClient: (cx, cy) => {
        const r = el.getBoundingClientRect()
        return sigma.viewportToGraph({ x: cx - r.left, y: cy - r.top })
      },
    }
    const unbind = bindInteractions(sigma, setOverlay)
    const ro = new ResizeObserver(() => sigma.resize())
    ro.observe(el)
    force((n) => n + 1)
    return () => {
      unbind()
      ro.disconnect()
      sigma.kill()
      sigmaRef.current = null
      apiRef.current = null
      lit.current = []
    }
  }, [graph, readOnly, apiRef])

  // Tema: un solo setStyles al cambiar, nunca durante un zoom (ADR 0003).
  useEffect(() => {
    sigmaRef.current?.setStyles(stylesFor(theme))
  }, [theme])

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
      className="relative h-full w-full overflow-hidden bg-canvas outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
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
      <p id="graph-canvas-hint" className="sr-only">
        {t('graph.canvas_hint')}
      </p>
    </div>
  )
}

interface Box {
  x0: number
  y0: number
  x1: number
  y1: number
}

/** Caja que contiene los nodos (todos, o solo `ids`); `null` si no hay ninguno. */
function bounds(sigma: Sigma, ids?: string[]): Box | null {
  const g = sigma.getGraph()
  const b: Box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity }
  let n = 0
  const add = (a: Record<string, unknown>) => {
    b.x0 = Math.min(b.x0, a.x as number)
    b.y0 = Math.min(b.y0, a.y as number)
    b.x1 = Math.max(b.x1, a.x as number)
    b.y1 = Math.max(b.y1, a.y as number)
    n++
  }
  if (ids) {
    for (const id of ids) if (g.hasNode(id)) add(g.getNodeAttributes(id))
  } else g.forEachNode((_, a) => add(a))
  return n ? b : null
}
