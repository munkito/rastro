import type { GraphModel } from '../../sync/model'
import type { Entity } from '../../sync/types'
import { isSafePattern } from './safeRegex'

/** Un dato del panel por tipo, como lo declara un paquete en `entity_details` (F6c, ADR 0018). */
export interface EntityFact {
  package: string
  id: string
  label: string
  label_en: string
  property?: string[]
  neighbors?: {
    types: string[]
    labels?: string[]
    match?: string
    show: 'count' | 'list' | 'exists' | 'min_max'
    max?: number
    property?: string
    property_max?: string
  }
  format: 'text' | 'number' | 'date' | 'bool' | 'url' | 'list'
  from: string[]
}

export type FactResult =
  | { kind: 'empty' }
  | { kind: 'value'; value: unknown }
  | { kind: 'list'; items: { id: string; value: string }[]; more: number }
  | { kind: 'range'; min: string; max: string }

type TypeInfo = Record<string, { ancestors?: string[] } | undefined>

/** El texto que mira `match`: la expresión viene del manifiesto, el texto de una fuente (F6c-PLAN, riesgos). */
const MATCH_SPAN = 512
const MAX_LIST = 50
const EMPTY: FactResult = { kind: 'empty' }

const present = (v: unknown) => v !== undefined && v !== null && v !== '' && !(Array.isArray(v) && v.length === 0)

function compile(src: string | undefined): RegExp | null | undefined {
  if (src === undefined) return undefined
  if (!isSafePattern(src)) return null // segunda barrera contra el retroceso exponencial (ADR 0018)
  try {
    return new RegExp(src)
  } catch {
    return null // una expresión que no compila deja el dato sin datos, no rompe el panel
  }
}

/** Vecinas de `e` (en los dos sentidos) que son de uno de `types` (o un subtipo) y, si se da, con esa etiqueta. */
function neighbors(e: Entity, model: GraphModel, types: string[], labels: string[] | undefined, info: TypeInfo): Entity[] {
  const want = new Set(types)
  const isA = (t: string) => want.has(t) || (info[t]?.ancestors ?? []).some((a) => want.has(a))
  const out = new Map<string, Entity>()
  for (const lid of model.linkIdsOf(e.id)) {
    const l = model.links.get(lid)
    if (!l || (labels && !labels.includes(l.label))) continue
    const other = model.entities.get(l.source_id === e.id ? l.target_id : l.source_id)
    if (other && other.id !== e.id && isA(other.type_id)) out.set(other.id, other)
  }
  return [...out.values()]
}

/** Calcula un dato solo con lo que ya está en el grafo cargado: no hace ninguna petición (F6c-01). */
export function evaluate(f: EntityFact, e: Entity, model: GraphModel, info: TypeInfo = {}): FactResult {
  if (f.property) {
    const name = f.property.find((p) => present(e.properties[p]))
    return name ? { kind: 'value', value: e.properties[name] } : EMPTY
  }
  const n = f.neighbors
  if (!n) return EMPTY
  const re = compile(n.match)
  if (re === null) return EMPTY
  const all = neighbors(e, model, n.types, n.labels, info)
  const found = re ? all.filter((x) => re.test(x.value.slice(0, MATCH_SPAN))) : all
  // con `match`, si hay vecinas pero ninguna encaja, la respuesta es «no» (p. ej. TXT sin SPF), no «sin datos»
  if (found.length === 0) return n.show === 'exists' && re && all.length > 0 ? { kind: 'value', value: false } : EMPTY
  switch (n.show) {
    case 'count':
      return { kind: 'value', value: found.length }
    case 'exists':
      return { kind: 'value', value: true }
    case 'list': {
      const max = Math.min(Math.max(n.max ?? 10, 1), MAX_LIST)
      const sorted = found.map((x) => ({ id: x.id, value: x.value })).sort((a, b) => a.value.localeCompare(b.value))
      return { kind: 'list', items: sorted.slice(0, max), more: Math.max(sorted.length - max, 0) }
    }
    case 'min_max': {
      const col = (p: string | undefined) =>
        found
          .map((x) => (p ? x.properties[p] : undefined))
          .filter((v): v is string => typeof v === 'string' && v !== '')
          .sort()
      const lo = col(n.property)
      const hi = col(n.property_max ?? n.property)
      const min = lo[0]
      const max = hi[hi.length - 1]
      return min !== undefined && max !== undefined ? { kind: 'range', min, max } : EMPTY
    }
  }
}
