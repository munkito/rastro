import type { GraphModel } from '../../sync/model'
import type { Entity } from '../../sync/types'
import { evaluate, matchedLinks, type EntityFact } from './facts'

/** De dónde sale un dato del panel por tipo (F8-PLAN D6). */
export type FactOrigin = { kind: 'sources'; items: { transform: string; source?: string }[] } | { kind: 'manual' }

type TypeInfo = Record<string, { ancestors?: string[] } | undefined>
interface Contribution {
  transform: string
  source?: string
}

/** Las aportaciones de procedencia bien formadas; una malformada se ignora, no rompe el panel. */
function contributions(items: unknown[] | undefined): Contribution[] {
  const out: Contribution[] = []
  for (const x of Array.isArray(items) ? items : []) {
    if (!x || typeof x !== 'object') continue
    const { transform_id, source_name } = x as { transform_id?: unknown; source_name?: unknown }
    if (typeof transform_id !== 'string' || !transform_id) continue
    out.push(typeof source_name === 'string' && source_name ? { transform: transform_id, source: source_name } : { transform: transform_id })
  }
  return out
}

function unique(list: Contribution[]): Contribution[] {
  const seen = new Map<string, Contribution>()
  for (const c of list) if (!seen.has(c.transform)) seen.set(c.transform, c)
  return [...seen.values()].sort((a, b) => a.transform.localeCompare(b.transform))
}

/**
 * Procedencia de un dato, sin peticiones y sin procedencia por propiedad en el servidor:
 * - dato de propiedad: las aportaciones de la entidad de un transform de su `from` (los que declaran que lo traen);
 * - dato de vecinas: las aportaciones de los enlaces que lo forman (de cualquier transform).
 * Sin ninguna, el dato se escribió a mano o llegó por una importación. Un dato sin valor no tiene procedencia (`null`).
 */
export function factOrigin(f: EntityFact, e: Entity, model: GraphModel, info: TypeInfo = {}): FactOrigin | null {
  if (evaluate(f, e, model, info).kind === 'empty') return null
  let found: Contribution[]
  if (f.property) {
    const from = new Set(f.from)
    found = contributions(e.provenance).filter((c) => from.has(c.transform))
  } else {
    found = matchedLinks(f, e, model, info).flatMap((l) => contributions(l.provenance))
  }
  const items = unique(found)
  return items.length ? { kind: 'sources', items } : { kind: 'manual' }
}
