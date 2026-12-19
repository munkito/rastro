/**
 * Filtros con nombre (F3b-B2): se guardan por grafo y usuario en las preferencias, como el borrador del diálogo.
 * Lo que vuelve del servidor se revisa antes de usarlo: un campo raro no rompe el diálogo.
 */
import { create } from 'zustand'
import { onPrefsLoaded, savePrefs, type Prefs } from '../viewlets/prefs'
import type { PropOp } from './filter'
import { newCond, type CondKind, type Draft, type DraftCond } from './filterDraft'

export const MAX_FILTERS = 50
export const MAX_FILTER_NAME = 80
const KINDS: readonly CondKind[] = ['type', 'prop', 'bookmark', 'weight', 'transform', 'provDate']
const OPS: readonly PropOp[] = ['contains', 'eq', 'ne', 'regex', 'gt', 'lt', 'between']
/** Más condiciones que esto no salen del diálogo: un filtro guardado con más se descarta. */
const MAX_CONDS = 50

export interface SavedFilter {
  name: string
  draft: Draft
}

const str = (v: unknown, max = 1000) => (typeof v === 'string' ? v.slice(0, max) : '')

/** Un borrador válido a partir de lo guardado, o `null` si no lo es. */
export function sanitizeDraft(x: unknown): Draft | null {
  if (!x || typeof x !== 'object') return null
  const o = x as Record<string, unknown>
  if ((o.mode !== 'and' && o.mode !== 'or') || !Array.isArray(o.conds) || !o.conds.length || o.conds.length > MAX_CONDS) return null
  const conds: DraftCond[] = []
  for (const c of o.conds) {
    if (!c || typeof c !== 'object') return null
    const r = c as Record<string, unknown>
    if (!KINDS.includes(r.kind as CondKind)) return null
    const op = OPS.includes(r.op as PropOp) ? (r.op as PropOp) : 'contains'
    conds.push({
      ...newCond(r.kind as CondKind),
      choice: str(r.choice, 200),
      name: str(r.name, 200) || 'value',
      op,
      value: str(r.value),
      value2: str(r.value2),
    })
  }
  return { mode: o.mode, conds }
}

/** Recorta a MAX_FILTER_NAME unidades sin partir un emoji (un surrogate suelto no se puede guardar). */
function clip(s: string): string {
  const cut = s.slice(0, MAX_FILTER_NAME)
  return /[\uD800-\uDBFF]$/.test(cut) ? cut.slice(0, -1) : cut
}

export function fromPrefs(p: Prefs): SavedFilter[] {
  const out: SavedFilter[] = []
  for (const f of Array.isArray(p.filters) ? p.filters : []) {
    const name = typeof f?.name === 'string' ? clip(f.name.trim()) : ''
    const draft = sanitizeDraft(f?.filter)
    if (name && draft && !out.some((o) => o.name === name)) out.push({ name, draft })
  }
  return out.slice(0, MAX_FILTERS)
}

interface State {
  graphId: string | null
  list: SavedFilter[]
}
export const useSavedFilters = create<State>(() => ({ graphId: null, list: [] }))

function persist(list: SavedFilter[]): void {
  useSavedFilters.setState({ list })
  const { graphId } = useSavedFilters.getState()
  if (graphId) savePrefs(graphId, { filters: list.map((f) => ({ name: f.name, filter: f.draft })) })
}

/** Guarda con ese nombre (sustituye si ya existe). Devuelve `false` si ya hay 50 y el nombre es nuevo. */
export function saveFilter(name: string, draft: Draft): boolean {
  const n = clip(name.trim())
  const list = useSavedFilters.getState().list
  const i = list.findIndex((f) => f.name === n)
  if (!n || (i < 0 && list.length >= MAX_FILTERS)) return false
  const next = i < 0 ? [...list, { name: n, draft }] : list.map((f, j) => (j === i ? { name: n, draft } : f))
  persist(next)
  return true
}

export function deleteFilter(name: string): void {
  persist(useSavedFilters.getState().list.filter((f) => f.name !== name))
}

/** Deshace un borrado: vuelve a su sitio, salvo que entretanto se haya guardado otro con ese nombre o no quepa. */
export function restoreFilter(f: SavedFilter, index: number): boolean {
  const list = useSavedFilters.getState().list
  if (list.some((x) => x.name === f.name) || list.length >= MAX_FILTERS) return false
  const next = [...list]
  next.splice(Math.max(0, Math.min(index, list.length)), 0, f)
  persist(next)
  return true
}

// las preferencias del grafo abierto traen sus filtros
onPrefsLoaded((graphId, p) => useSavedFilters.setState({ graphId, list: fromPrefs(p) }))
