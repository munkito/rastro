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

export function nodeAttrs(e: Entity, look: Look) {
  return {
    x: e.x,
    y: e.y,
    size: NODE_SIZE,
    color: look.color(e.type_id),
    image: look.icon(e.type_id),
    label: e.value,
    opacity: e.provisional ? PROVISIONAL_OPACITY : 1,
    // los layouts leen `pinned` y no mueven esos nodos (F1-06)
    pinned: e.pinned,
    // aro de bookmark (DESIGN_SYSTEM §2.4); ausente si no hay bookmark
    ...(bookmarkColor(e.bookmark) ? { ring: bookmarkColor(e.bookmark) } : {}),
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
export function attachMirror(model: GraphModel, graph: Graph, look: () => Look): ModelListener & { rebuild(): void } {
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
    rebuild() {
      graph.clear()
      const lk = look()
      for (const e of model.entities.values()) graph.addNode(e.id, nodeAttrs(e, lk))
      for (const l of model.links.values()) putLink(l)
    },
  }
  return listener
}
