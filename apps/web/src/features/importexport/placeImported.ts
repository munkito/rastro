import { layoutInput, moveBodies } from '../analysis/applyLayout'
import type { LayoutRequest } from '../analysis/layoutCompute'
import { SEPARATE_MAX_NODES, separateLabels, type View } from '../analysis/labelFit'
import { boxWidth, SPACING, type LayoutNode, type Positions } from '../analysis/layouts'
import type { GraphEngine } from '../graph/sync/engine'
import type { OpBody } from '../graph/sync/types'

export type LayoutRunner = (req: LayoutRequest) => Promise<Positions>

/** Entidades que creó una importación: las que borra su inversa (las fusionadas se restauran, no se borran). */
export function createdIds(inverse: OpBody[]): string[] {
  return inverse.flatMap((op) => (op.type === 'delete' ? op.payload.entity_ids : []))
}

/**
 * Coloca lo importado (F4a): un layout orgánico solo de las entidades nuevas (cada una junto a su par enlazado),
 * a la derecha de lo que ya había, y separadas las etiquetas contando lo de antes, quieto, para que ninguna pise a
 * otra al encuadrar todo. Va en modo `quiet`: lo deshace el mismo «Deshacer» de la importación.
 * Devuelve cuántas movió (0 si no hay nada que mover o el layout falla: se quedan en la rejilla del servidor).
 */
export async function placeImported(
  engine: GraphEngine,
  created: readonly string[],
  hidden: ReadonlySet<string>,
  run: LayoutRunner,
  view?: View,
): Promise<number> {
  if (!created.length) return 0
  const { nodes, edges } = layoutInput(engine.model, created, hidden)
  if (!nodes.some((n) => !n.pinned)) return 0
  let pos: Positions
  try {
    pos = await run({ kind: 'organic', nodes, edges, view })
  } catch {
    return 0
  }
  const fresh = new Set(created)
  const old = layoutInput(engine.model, null, hidden).nodes.filter((n) => !fresh.has(n.id))
  pos = beside(old, nodes, pos)
  if (view && old.length + nodes.length <= SEPARATE_MAX_NODES) pos = roomWith(old, nodes, pos, view)
  // lo que haya cambiado mientras tanto manda: solo se mueven las nuevas, desde donde estén ahora
  const bodies = moveBodies(layoutInput(engine.model, created, hidden).nodes, pos)
  if (!bodies.length || !engine.submit(bodies, 'quiet')) return 0
  return bodies.reduce((s, b) => s + (b.type === 'move' ? b.payload.positions.length : 0), 0)
}

/** Caja de unos nodos con su etiqueta (a la derecha del icono). */
function box(ps: { x: number; y: number; value: string }[]) {
  let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity]
  for (const p of ps) {
    x0 = Math.min(x0, p.x)
    x1 = Math.max(x1, p.x + boxWidth(p.value))
    y0 = Math.min(y0, p.y)
    y1 = Math.max(y1, p.y)
  }
  return { x0, x1, cy: (y0 + y1) / 2 }
}

/** Lleva el bloque nuevo a la derecha de lo que había, centrado en alto con ello. */
function beside(old: LayoutNode[], nodes: LayoutNode[], pos: Positions): Positions {
  if (!old.length) return pos
  const placed = nodes.filter((n) => pos.has(n.id)).map((n) => ({ ...n, ...pos.get(n.id)! }))
  const o = box(old)
  const b = box(placed)
  const dx = o.x1 + SPACING * 2 - b.x0
  const dy = o.cy - b.cy
  return new Map(placed.map((n) => [n.id, { x: n.x + dx, y: n.y + dy }]))
}

/** Separa las etiquetas del bloque nuevo contando las de antes, que no se mueven. */
function roomWith(old: LayoutNode[], nodes: LayoutNode[], pos: Positions, view: View): Positions {
  const ps = [
    ...old.map((n) => ({ id: n.id, x: n.x, y: n.y, label: n.value, pinned: true, scale: n.scale })),
    ...nodes.map((n) => ({ id: n.id, ...(pos.get(n.id) ?? n), label: n.value, pinned: n.pinned || !pos.has(n.id), scale: n.scale })),
  ]
  separateLabels(ps, view)
  return new Map(ps.filter((p) => pos.has(p.id)).map((p) => [p.id, { x: p.x, y: p.y }]))
}
