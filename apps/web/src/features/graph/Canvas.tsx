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
  const editing = useGraphStore((s) => s.editing)
  const wrap = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const sigmaRef = useRef<Sigma | null>(null)
  const lit = useRef<string[]>([])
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
      setPosition: (n, p) => useGraphStore.getState().engine?.moveTo(n, p.x, p.y),
    })
    sigmaRef.current = sigma
    const fit = () => {
      const b = bounds(sigma)
      if (!b) return void sigma.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1 })
      const { width, height } = sigma.getDimensions()
      const mid = sigma.graphToFramedGraph({ x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2 })
      const ratio = Math.min(20, Math.max(0.05, Math.max((b.x1 - b.x0) / width, (b.y1 - b.y0) / height) * 2.2, 0.25))
      void sigma.getCamera().animate({ x: mid.x, y: mid.y, ratio }, { duration: 0 })
    }
    fit()
    apiRef.current = {
      zoomIn: () => void sigma.getCamera().zoomIn({ duration: 180 }),
      zoomOut: () => void sigma.getCamera().zoomOut({ duration: 180 }),
      fit,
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

  const s = sigmaRef.current
  const editNode = editing && s && graph.hasNode(editing) ? graph.getNodeAttributes(editing) : null
  const editPos = editNode && s ? s.graphToViewport({ x: editNode.x as number, y: editNode.y as number }) : null
  const onKeyDown = (e: React.KeyboardEvent) => {
    if ((e.target as HTMLElement).tagName === 'INPUT') return
    const st = useGraphStore.getState()
    const mod = e.ctrlKey || e.metaKey
    if (e.key === 'Delete') st.deleteSelection()
    else if (e.key === 'Escape') st.select([])
    else if ((e.key === 'Enter' || e.key === 'F2') && st.selection.length === 1) st.startEdit(st.selection[0]!)
    else if (mod && e.key.toLowerCase() === 'z') (e.shiftKey ? st.redo : st.undo)()
    else if (mod && e.key.toLowerCase() === 'y') st.redo()
    else return
    e.preventDefault()
  }

  return (
    <div
      ref={wrap}
      tabIndex={0}
      role="application"
      aria-label={t('graph.canvas')}
      aria-describedby="graph-canvas-hint"
      onKeyDown={onKeyDown}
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

function bounds(sigma: Sigma) {
  const g = sigma.getGraph()
  if (g.order === 0) return null
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  g.forEachNode((_, a) => {
    x0 = Math.min(x0, a.x as number)
    y0 = Math.min(y0, a.y as number)
    x1 = Math.max(x1, a.x as number)
    y1 = Math.max(y1, a.y as number)
  })
  return { x0, y0, x1, y1 }
}
