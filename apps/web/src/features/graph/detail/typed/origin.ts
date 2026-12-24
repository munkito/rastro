import type { GraphModel } from '../../sync/model'
import type { Entity } from '../../sync/types'
import { evaluate, matchedLinks, type EntityFact } from './facts'

/** De dónde sale un dato del panel por tipo (F8-PLAN D6). */
export type FactOrigin = { kind: 'sources'; items: { transform: string; source?: string }[] } | { kind: 'manual' }

type TypeInfo = Record<string, { ancestors?: string[] } | undefined>
interface Contribution {
  transform: string
  source?: string
  /** Instante (ms) en que se ejecutó, si la procedencia lo trae y se lee. */
  at?: number
}

/** Margen entre el `executed_at` de la procedencia y el `updated_at` de la entidad que el mismo transform escribe. */
const WRITE_TOLERANCE_MS = 60_000

/** Las aportaciones de procedencia bien formadas; una malformada se ignora, no rompe el panel. */
function contributions(items: unknown[] | undefined): Contribution[] {
  const out: Contribution[] = []
  for (const x of Array.isArray(items) ? items : []) {
    if (!x || typeof x !== 'object') continue
    const { transform_id, source_name, executed_at } = x as { transform_id?: unknown; source_name?: unknown; executed_at?: unknown }
    if (typeof transform_id !== 'string' || !transform_id) continue
    const c: Contribution = { transform: transform_id }
    if (typeof source_name === 'string' && source_name) c.source = source_name
    const at = typeof executed_at === 'string' ? Date.parse(executed_at) : NaN
    if (Number.isFinite(at)) c.at = at
    out.push(c)
  }
  return out
}

function unique(list: Contribution[]): Contribution[] {
  const seen = new Map<string, Contribution>()
  for (const c of list) if (!seen.has(c.transform)) seen.set(c.transform, { transform: c.transform, ...(c.source ? { source: c.source } : {}) })
  return [...seen.values()].sort((a, b) => a.transform.localeCompare(b.transform))
}

/**
 * ¿Se tocó la entidad después de que la escribiera el último transform? El servidor no guarda procedencia por propiedad
 * (`update_entity` conserva la de la entidad), así que un valor escrito a mano heredaría la atribución. Si `updated_at`
 * supera con margen la aportación más reciente de cualquier transform, el valor actual no es el suyo. Sin fechas legibles
 * no se puede saber y se mantiene la atribución.
 */
function editedAfter(e: Entity, all: Contribution[]): boolean {
  const updated = typeof e.updated_at === 'string' ? Date.parse(e.updated_at) : NaN
  const times = all.map((c) => c.at).filter((t): t is number => t !== undefined)
  if (!Number.isFinite(updated) || !times.length) return false
  return updated - Math.max(...times) > WRITE_TOLERANCE_MS
}

/**
 * Procedencia de un dato, sin peticiones y sin procedencia por propiedad en el servidor:
 * - dato de propiedad: las aportaciones de la entidad de un transform de su `from` (los que declaran que lo traen);
 * - dato de vecinas: las aportaciones de los enlaces que lo forman (de cualquier transform).
 * Sin ninguna, o si la entidad se tocó después del último transform, el dato se escribió a mano o llegó por una importación. Un dato sin valor no tiene procedencia (`null`).
 */
export function factOrigin(f: EntityFact, e: Entity, model: GraphModel, info: TypeInfo = {}): FactOrigin | null {
  if (evaluate(f, e, model, info).kind === 'empty') return null
  let found: Contribution[]
  if (f.property) {
    const from = new Set(f.from)
    const all = contributions(e.provenance)
    found = editedAfter(e, all) ? [] : all.filter((c) => from.has(c.transform))
  } else {
    found = matchedLinks(f, e, model, info).flatMap((l) => contributions(l.provenance))
  }
  const items = unique(found)
  return items.length ? { kind: 'sources', items } : { kind: 'manual' }
}
