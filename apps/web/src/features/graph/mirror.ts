import Graph from 'graphology'
import { bookmarkColor } from './bookmarks'
import type { GraphModel, ModelListener } from './sync/model'
import type { Entity, Link } from './sync/types'

export interface Look {
  color(typeId: string): string
  icon(typeId: string): string
}

export const NODE_SIZE = 12
export const PROVISIONAL_OPACITY = 0.45

/** Aspecto que pone un viewlet (F3b-B4) encima del de su tipo: tamaño relativo y color; o el halo de un paso de machine (F5). */
export interface NodeStyle {
  factor: number
  /** Sin color, el de su tipo (una vista que solo cambia el tamaño). */
  color?: string
  /** Halo por fuera del aro de bookmark (colores por paso de machine, DESIGN_SYSTEM §17.1). */
  halo?: string
}
/** Quién pinta: «Ver por» (viewlets) o los colores por paso de una machine. Se combinan, no se pisan. */
export type StyleSourceKey = 'viewlet' | 'machine'
const sources = new Map<StyleSourceKey, (id: string) => NodeStyle | undefined>()

/** Estilo combinado de las fuentes: los factores se multiplican; color y halo, el último que lo ponga. */
function styleOf(id: string): NodeStyle | undefined {
  let out: NodeStyle | undefined
  for (const fn of sources.values()) {
    const st = fn(id)
    if (!st) continue
    out = { factor: (out?.factor ?? 1) * st.factor, color: st.color ?? out?.color, halo: st.halo ?? out?.halo }
  }
  return out
}

/** Factor de tamaño que «Ver por» da ahora a una entidad (1 sin «Ver por»): las distribuciones lo cuentan. */
export function styleFactor(id: string): number {
  const f = styleOf(id)?.factor
  return typeof f === 'number' && Number.isFinite(f) && f > 0 ? f : 1
}

/** Quien pinta por métrica, propiedad o paso registra aquí su estilo; `null` quita el suyo. */
export function setStyleSource(fn: ((id: string) => NodeStyle | undefined) | null, key: StyleSourceKey = 'viewlet'): void {
  if (fn) sources.set(key, fn)
  else sources.delete(key)
}

export function nodeAttrs(e: Entity, look: Look) {
  const st = styleOf(e.id)
  return {
    x: e.x,
    y: e.y,
    size: st ? NODE_SIZE * st.factor : NODE_SIZE,
    color: st?.color ?? look.color(e.type_id),
    image: look.icon(e.type_id),
    label: e.value,
    opacity: e.provisional ? PROVISIONAL_OPACITY : 1,
    // los layouts leen `pinned` y no mueven esos nodos (F1-06)
    pinned: e.pinned,
    // aro de bookmark (DESIGN_SYSTEM §2.4); ausente si no hay bookmark
    ...(bookmarkColor(e.bookmark) ? { ring: bookmarkColor(e.bookmark) } : {}),
    ...(st?.halo ? { halo: st.halo } : {}),
  }
}

/** Puntas de flecha según `direction`: `forward` apunta al destino, `reverse` al origen. */
export function edgeAttrs(l: Link) {
  return {
    size: edgeSize(l),
    head: l.direction === 'forward' || l.direction === 'both' ? 'arrow' : 'none',
    tail: l.direction === 'reverse' || l.direction === 'both' ? 'arrow' : 'none',
    ...(l.color ? { color: l.color } : {}),
  }
}

/** Grosor de DESIGN_SYSTEM.md §2.5: de 1 a 5 px según `thickness`, escalado por `count` en log. */
export const edgeSize = (l: Link) => Math.min(5, Math.max(1, l.thickness) * (1 + Math.log2(Math.max(1, l.count)) * 0.5))

export function newGraph(): Graph {
  return new Graph({ type: 'directed', multi: true })
}

/**
 * Mantiene una instancia de graphology al día con el modelo. Solo escribe lo que cambia: sigma
 * recibe las altas, bajas y cambios de atributos sin que haya que rehacer el grafo entero.
 */
export function attachMirror(model: GraphModel, graph: Graph, look: () => Look): ModelListener & { rebuild(): void; restyle(): void } {
  const putLink = (l: Link) => {
    if (graph.hasEdge(l.id)) graph.dropEdge(l.id)
    if (!graph.hasNode(l.source_id) || !graph.hasNode(l.target_id)) return
    graph.addEdgeWithKey(l.id, l.source_id, l.target_id, edgeAttrs(l))
  }
  const listener = {
    entity(id: string, e: Entity | null) {
      if (!e) {
        if (graph.hasNode(id)) graph.dropNode(id)
        return
      }
      const a = nodeAttrs(e, look())
      if (graph.hasNode(id)) graph.replaceNodeAttributes(id, a)
      else {
        graph.addNode(id, a)
        // enlaces que esperaban a esta entidad
        for (const lid of model.linkIdsOf(id)) {
          const l = model.links.get(lid)
          if (l && !graph.hasEdge(lid)) putLink(l)
        }
      }
    },
    link(id: string, l: Link | null) {
      if (!l) {
        if (graph.hasEdge(id)) graph.dropEdge(id)
        return
      }
      putLink(l)
    },
    reset() {
      listener.rebuild()
    },
    /** Vuelve a aplicar tamaño, color y halo a todos los nodos (al cambiar el viewlet), sin rehacer el grafo. */
    restyle() {
      const lk = look()
      graph.updateEachNodeAttributes((id, attrs) => {
        const e = model.entities.get(id)
        if (!e) return attrs
        const a = nodeAttrs(e, lk)
        // el halo va y viene con el paso que lo pinta: sin él, el atributo se quita
        const { halo: _old, ...rest } = attrs
        void _old
        return a.halo ? { ...rest, size: a.size, color: a.color, halo: a.halo } : { ...rest, size: a.size, color: a.color }
      })
    },
    rebuild() {
      graph.clear()
      const lk = look()
      for (const e of model.entities.values()) graph.addNode(e.id, nodeAttrs(e, lk))
      for (const l of model.links.values()) putLink(l)
    },
  }
  return listener
}
