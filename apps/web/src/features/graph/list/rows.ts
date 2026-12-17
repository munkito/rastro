import { BOOKMARKS } from '../bookmarks'
import type { Entity } from '../sync/types'

export type ColId = 'type' | 'value' | 'bookmark' | 'weight' | 'created' | 'author'
export const COLUMNS: readonly ColId[] = ['type', 'value', 'bookmark', 'weight', 'created', 'author']

export interface Row {
  id: string
  entity: Entity
  type: string
  typeL: string
  valueL: string
  authorL: string
  /** Posición del bookmark en el orden `ninguno, rojo…`, para ordenar. */
  mark: number
}

export interface Sort {
  col: ColId
  dir: 'asc' | 'desc'
}

/** Filtros por columna: texto (contiene) salvo `bookmark` (`any`, `none` o un color) y `weight` (mínimo). */
export type Filters = Partial<Record<ColId, string>>

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

/** Una fila por entidad; las entidades son inmutables, así que la fila se puede reutilizar mientras no cambie. */
export function makeRow(e: Entity, typeLabel: string): Row {
  return {
    id: e.id,
    entity: e,
    type: typeLabel,
    typeL: typeLabel.toLowerCase(),
    valueL: e.value.toLowerCase(),
    authorL: (e.created_by ?? '').toLowerCase(),
    mark: e.bookmark ? BOOKMARKS.indexOf(e.bookmark as (typeof BOOKMARKS)[number]) + 1 : 0,
  }
}

export function filterRows(rows: Row[], f: Filters): Row[] {
  const text = (k: 'type' | 'value' | 'author') => (f[k] ?? '').trim().toLowerCase()
  const t = text('type')
  const v = text('value')
  const a = text('author')
  const c = (f.created ?? '').trim()
  const b = f.bookmark ?? 'any'
  const w = f.weight?.trim() ? Number(f.weight) : NaN
  if (!t && !v && !a && !c && b === 'any' && Number.isNaN(w)) return rows
  return rows.filter((r) => {
    const e = r.entity
    if (t && !r.typeL.includes(t)) return false
    if (v && !r.valueL.includes(v)) return false
    if (a && !r.authorL.includes(a)) return false
    if (c && !(e.created_at ?? '').includes(c)) return false
    if (b === 'none' ? e.bookmark !== null : b !== 'any' && e.bookmark !== b) return false
    if (!Number.isNaN(w) && e.weight < w) return false
    return true
  })
}

export function sortRows(rows: Row[], sort: Sort | null): Row[] {
  if (!sort) return rows
  const k = sort.dir === 'asc' ? 1 : -1
  const key: Record<ColId, (a: Row, b: Row) => number> = {
    type: (a, b) => collator.compare(a.type, b.type),
    value: (a, b) => collator.compare(a.entity.value, b.entity.value),
    bookmark: (a, b) => a.mark - b.mark,
    weight: (a, b) => a.entity.weight - b.entity.weight,
    created: (a, b) => (a.entity.created_at ?? '').localeCompare(b.entity.created_at ?? ''),
    author: (a, b) => collator.compare(a.entity.created_by ?? '', b.entity.created_by ?? ''),
  }
  return rows.slice().sort((a, b) => k * key[sort.col](a, b) || (a.id < b.id ? -1 : 1))
}
