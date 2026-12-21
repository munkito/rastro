import { create } from 'zustand'

/**
 * Estado de la vista de F3a (docs/F3a-PLAN.md §1.2): lo oculto y lo marcado. Solo cambia lo que se
 * ve: no crea operaciones, no se guarda y se vacía al cambiar de grafo.
 */
/** `step`: las entidades de un paso de machine al pasar por su fila del panel (F5-24); no sale en el estado del análisis. */
export type MarkReason = 'path' | 'search' | 'filter' | 'step'
export interface Marked {
  reason: MarkReason
  nodes: string[]
  links: string[]
}

export interface ViewStore {
  hidden: ReadonlySet<string>
  marked: Marked | null
  hide(ids: Iterable<string>): void
  /** Deja visibles solo `keep`: oculta el resto de `all`. */
  isolate(all: Iterable<string>, keep: Iterable<string>): void
  showAll(): void
  mark(m: Marked | null): void
  reset(): void
}

const EMPTY: ReadonlySet<string> = new Set()

export const useViewStore = create<ViewStore>((set, get) => ({
  hidden: EMPTY,
  marked: null,
  hide(ids) {
    const next = new Set(get().hidden)
    for (const id of ids) next.add(id)
    if (next.size !== get().hidden.size) set({ hidden: next })
  },
  isolate(all, keep) {
    const k = new Set(keep)
    const next = new Set<string>()
    for (const id of all) if (!k.has(id)) next.add(id)
    set({ hidden: next.size ? next : EMPTY })
  },
  showAll() {
    if (get().hidden.size) set({ hidden: EMPTY })
  },
  mark(m) {
    set({ marked: m && (m.nodes.length || m.links.length) ? m : null })
  },
  reset() {
    set({ hidden: EMPTY, marked: null })
  },
}))
