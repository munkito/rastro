import type { Cond, Filter, PropOp } from './filter'

/** Lo que el usuario escribe en el diálogo de filtros: todo texto, hasta aplicarlo. */
export type CondKind = Cond['kind']
export interface DraftCond {
  kind: CondKind
  /** tipo, color de marcador («none» = sin marcador) o id de transform, según el `kind` */
  choice: string
  name: string
  op: PropOp
  value: string
  value2: string
}
export interface Draft {
  mode: 'and' | 'or'
  conds: DraftCond[]
}

export const newCond = (kind: CondKind = 'type', choice = ''): DraftCond => ({ kind, choice, name: 'value', op: 'contains', value: '', value2: '' })

const optNum = (s: string): number | undefined => (s.trim() === '' ? undefined : Number(s.replace(',', '.')))
const optStr = (s: string): string | undefined => (s.trim() === '' ? undefined : s.trim())

export function toFilter(d: Draft): Filter {
  const conds = d.conds.map((c): Cond => {
    switch (c.kind) {
      case 'type':
        return { kind: 'type', types: c.choice ? [c.choice] : [] }
      case 'prop':
        return { kind: 'prop', name: c.name.trim() || 'value', op: c.op, value: c.value, ...(c.op === 'between' ? { value2: c.value2 } : {}) }
      case 'bookmark':
        return { kind: 'bookmark', colors: [c.choice === 'none' || !c.choice ? null : c.choice] }
      case 'weight': {
        const min = optNum(c.value)
        const max = optNum(c.value2)
        return { kind: 'weight', ...(min !== undefined ? { min } : {}), ...(max !== undefined ? { max } : {}) }
      }
      case 'transform':
        return { kind: 'transform', ids: c.choice ? [c.choice] : [] }
      case 'provDate': {
        const from = optStr(c.value)
        const to = optStr(c.value2)
        return { kind: 'provDate', ...(from ? { from } : {}), ...(to ? { to } : {}) }
      }
    }
  })
  return { mode: d.mode, conds }
}

/** Ids de transform que aparecen en la procedencia de las entidades, para ofrecerlos en el filtro. */
export function transformIds(entities: Iterable<{ provenance?: unknown[] }>): string[] {
  const out = new Set<string>()
  for (const e of entities)
    for (const p of Array.isArray(e.provenance) ? e.provenance : [])
      if (p && typeof p === 'object' && typeof (p as Record<string, unknown>).transform_id === 'string') out.add((p as Record<string, string>).transform_id!)
  return [...out].sort()
}
