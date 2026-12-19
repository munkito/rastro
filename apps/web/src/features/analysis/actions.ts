/**
 * Acciones de F3a sobre el grafo abierto: unen las funciones puras con los stores. La interfaz
 * (AnalysisMenu, SearchBar, FilterDialog) solo llama a estas.
 */
import { create } from 'zustand'
import { useGraphStore } from '../graph/store'
import { compileFilter, matchIds, searchGraph, type Filter, type FilterError } from './filter'
import { layoutInput, moveBodies } from './applyLayout'
import type { Direction, LayoutKind } from './layoutCompute'
import { buildIndex, children, invert, neighbors, parents, sameType, shortestPath } from './relations'
import { runLayout, type LayoutErrorCode } from './runLayout'
import { useViewStore } from './viewStore'
import { LEGEND_MAX_PX } from '../viewlets/legendSize'

const graph = () => useGraphStore.getState()
const model = () => graph().engine?.model ?? null
/** Índice de relaciones sin lo oculto: lo que no se ve no sirve de paso ni de destino. */
const index = () => {
  const hidden = useViewStore.getState().hidden
  const links = [...(model()?.links.values() ?? [])]
  return buildIndex(hidden.size ? links.filter((l) => !hidden.has(l.source_id) && !hidden.has(l.target_id)) : links)
}
/** Solo entidades que existen y se ven. */
const visible = (ids: Iterable<string>) => {
  const m = model()
  const hidden = useViewStore.getState().hidden
  return [...ids].filter((id) => m?.entities.has(id) && !hidden.has(id))
}

export type RelationKind = 'parents' | 'children' | 'neighbors' | 'sameType' | 'invert'

/** Sustituye la selección por la relación pedida. Devuelve cuántas quedan seleccionadas. */
export function selectRelation(kind: RelationKind, hops = 1): number {
  const m = model()
  if (!m) return 0
  const sel = graph().selection
  let out: Iterable<string>
  switch (kind) {
    case 'parents':
      out = parents(index(), sel)
      break
    case 'children':
      out = children(index(), sel)
      break
    case 'neighbors':
      out = neighbors(index(), sel, Math.max(1, Math.min(10, Math.trunc(hops) || 1)))
      break
    case 'sameType':
      out = sameType(new Map([...m.entities.values()].map((e) => [e.id, e.type_id])), sel)
      break
    case 'invert':
      out = invert(m.entities.keys(), sel)
      break
  }
  const ids = visible(out)
  graph().select(ids)
  return ids.length
}

/** Camino entre las dos entidades seleccionadas: lo marca y devuelve los saltos (null si no hay). */
export function markPath(directed: boolean): number | null {
  const sel = graph().selection
  if (sel.length !== 2) return null
  const p = shortestPath(index(), sel[0]!, sel[1]!, { directed })
  useViewStore.getState().mark(p ? { reason: 'path', nodes: p.nodes, links: p.links } : null)
  return p ? p.links.length : null
}

export const hideSelection = () => {
  const sel = graph().selection
  useViewStore.getState().hide(sel)
  graph().select([])
}
/** Aislar sin nada seleccionado no hace nada (no se oculta todo el grafo por accidente). */
export const isolateSelection = () => {
  const m = model()
  const sel = graph().selection
  if (m && sel.length) useViewStore.getState().isolate(m.entities.keys(), sel)
}
export const showAll = () => useViewStore.getState().showAll()
export const clearMark = () => useViewStore.getState().mark(null)

export function search(q: string): string[] {
  const m = model()
  const ids = m ? visible(searchGraph(m.entities.values(), q)) : []
  useViewStore.getState().mark(ids.length ? { reason: 'search', nodes: ids, links: [] } : null)
  return ids
}

export type FilterAction = 'mark' | 'select' | 'isolate'
export function applyFilter(f: Filter, action: FilterAction): { ok: true; count: number } | { ok: false; error: FilterError } {
  const c = compileFilter(f)
  if (!c.ok) return c
  const m = model()
  const ids = m ? matchIds(m.entities.values(), c.test) : []
  if (action === 'isolate') {
    if (m) useViewStore.getState().isolate(m.entities.keys(), ids)
  } else {
    const shown = visible(ids)
    if (action === 'select') graph().select(shown)
    else useViewStore.getState().mark(shown.length ? { reason: 'filter', nodes: shown, links: [] } : null)
    return { ok: true, count: shown.length }
  }
  return { ok: true, count: ids.length }
}

// ---- layouts -------------------------------------------------------------------------------

export interface LayoutState {
  job: { kind: LayoutKind; done: number; stop: () => void } | null
  error: LayoutErrorCode | null
  /** `scope`: la selección sobre la que se aplicó, o null si fue todo lo visible (para encuadrarlo después). */
  last: { kind: LayoutKind; moved: number; scope: string[] | null } | null
}
export const useLayoutStore = create<LayoutState>(() => ({ job: null, error: null, last: null }))

/**
 * Tamaño útil del lienzo, para que la distribución deje sitio a las etiquetas. Se descuenta la franja de abajo
 * que «Ver todo» deja a lo que flota (avisos, leyenda), y siempre al menos la de la leyenda más alta: el aviso
 * «N colocadas» sale después, y la leyenda puede abrirse luego; si no, el siguiente «Ver todo» se aleja más de
 * lo previsto y alguna etiqueta deja de caber.
 */
export function canvasView(): { width: number; height: number } {
  const r = document.querySelector('[data-graph-canvas]')?.getBoundingClientRect()
  let h = LEGEND_MAX_PX
  for (const el of document.querySelectorAll('[data-canvas-overlay]')) h = Math.max(h, el.getBoundingClientRect().height)
  const inset = h + 24
  return r && r.width > 0 && r.height > 0
    ? { width: r.width, height: Math.max(r.height - inset, r.height / 2) }
    : { width: 1200, height: 800 }
}

/** Distribuye la selección (si hay 2 o más) o todo lo visible. Un layout a la vez. */

export async function layout(kind: LayoutKind, direction?: Direction): Promise<void> {
  const st = graph()
  const m = model()
  if (!m || !st.engine || st.readOnly || useLayoutStore.getState().job) return
  const sel = st.selection.length >= 2 ? st.selection : null
  const { nodes, edges } = layoutInput(m, sel, useViewStore.getState().hidden)
  const job = runLayout({ kind, nodes, edges, direction, view: canvasView() }, (done) => {
    const j = useLayoutStore.getState().job
    if (j) useLayoutStore.setState({ job: { ...j, done } })
  })
  useLayoutStore.setState({ job: { kind, done: 0, stop: job.stop }, error: null, last: null })
  try {
    const pos = await job.result
    // lo que haya cambiado mientras tanto (otra pestaña, un transform) manda: se recalcula sobre el modelo actual
    const fresh = layoutInput(m, sel, useViewStore.getState().hidden).nodes
    const bodies = moveBodies(fresh, pos)
    const moved = bodies.reduce((s, b) => s + (b.type === 'move' ? b.payload.positions.length : 0), 0)
    if (bodies.length) graph().engine?.submit(bodies)
    useLayoutStore.setState({ job: null, last: { kind, moved, scope: sel } })
  } catch (e) {
    useLayoutStore.setState({ job: null, error: (e instanceof Error && e.message === 'too_big' ? 'too_big' : 'failed') as LayoutErrorCode })
  }
}
