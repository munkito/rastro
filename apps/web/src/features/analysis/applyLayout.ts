import { styleFactor } from '../graph/mirror'
import type { GraphModel } from '../graph/sync/model'
import type { OpBody } from '../graph/sync/types'
import { changedPositions, type LayoutEdge, type LayoutNode, type Positions } from './layouts'

/** Lo mismo que el servidor acepta por operación (MAX_ITEMS_PER_OP). */
export const MOVES_PER_OP = 5000

/**
 * Entrada de un layout: todas las entidades visibles o solo `ids`, y los enlaces entre ellas.
 * Las ocultas no se distribuyen (no se ven, y moverlas a ciegas sorprende).
 */
export function layoutInput(
  model: GraphModel,
  ids: readonly string[] | null,
  hidden: ReadonlySet<string>,
): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  const pick = ids ? new Set(ids) : null
  const nodes: LayoutNode[] = []
  for (const e of model.entities.values()) {
    if (hidden.has(e.id) || (pick && !pick.has(e.id))) continue
    nodes.push({ id: e.id, x: e.x, y: e.y, type: e.type_id, value: e.value, pinned: e.pinned, scale: styleFactor(e.id) })
  }
  const inside = new Set(nodes.map((n) => n.id))
  const edges: LayoutEdge[] = []
  for (const l of model.links.values())
    if (inside.has(l.source_id) && inside.has(l.target_id)) edges.push({ source: l.source_id, target: l.target_id })
  return { nodes, edges }
}

/** Operaciones `move` de un layout, en trozos de MOVES_PER_OP: se envían juntas como una acción (un deshacer). */
export function moveBodies(nodes: LayoutNode[], pos: Positions): OpBody[] {
  const moves = changedPositions(nodes, pos)
  const out: OpBody[] = []
  for (let i = 0; i < moves.length; i += MOVES_PER_OP) out.push({ type: 'move', payload: { positions: moves.slice(i, i + MOVES_PER_OP) } })
  return out
}
