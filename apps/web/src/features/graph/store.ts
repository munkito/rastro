import type Graph from 'graphology'
import { create } from 'zustand'
import type { EntityType } from '@/lib/catalog.generated'
import { CATEGORY_COLORS, UNKNOWN_COLOR } from './catalog'
import { attachMirror, newGraph } from './mirror'
import { GraphEngine } from './sync/engine'
import type { Notice, SyncStatus } from './sync/engine'
import { opAddEntities, opAddLinks, opDelete, opUpdateEntity } from './sync/ops'
import { uuidv7 } from './sync/uuid7'
import type { Transport } from './sync/types'

export interface OpenOptions {
  transport: Transport
  types: EntityType[]
  icons: Record<string, string>
  readOnly: boolean
}

export interface GraphStore {
  phase: 'idle' | 'loading' | 'ready' | 'error'
  graph: Graph
  engine: GraphEngine | null
  readOnly: boolean
  types: Record<string, EntityType>
  /** En orden de selección: el primero es el origen al enlazar. */
  selection: string[]
  editing: string | null
  canUndo: boolean
  canRedo: boolean
  pending: number
  sync: SyncStatus
  notice: (Notice & { n: number }) | null
  entityCount: number
  linkCount: number
  open(o: OpenOptions): Promise<void>
  close(): void
  select(ids: string[], mode?: 'replace' | 'toggle' | 'add'): void
  startEdit(id: string | null): void
  create(typeId: string, x: number, y: number): string | null
  setValue(id: string, value: string): void
  deleteSelection(): void
  linkSelected(): void
  linkBetween(a: string, b: string): void
  togglePin(): void
  undo(): void
  redo(): void
  dismissNotice(): void
}

let noticeN = 0

export const useGraphStore = create<GraphStore>((set, get) => {
  const sync = () => {
    const e = get().engine
    if (!e) return
    set({
      canUndo: e.canUndo,
      canRedo: e.canRedo,
      pending: e.pendingCount,
      sync: e.status,
      entityCount: e.model.entities.size,
      linkCount: e.model.links.size,
      // una selección no puede quedarse apuntando a lo que ya no existe
      selection: get().selection.filter((id) => e.model.entities.has(id)),
      editing: get().editing && e.model.entities.has(get().editing!) ? get().editing : null,
    })
  }
  const mutating = () => {
    const { engine, readOnly } = get()
    return engine && !readOnly ? engine : null
  }

  return {
    phase: 'idle',
    graph: newGraph(),
    engine: null,
    readOnly: false,
    types: {},
    selection: [],
    editing: null,
    canUndo: false,
    canRedo: false,
    pending: 0,
    sync: 'idle',
    notice: null,
    entityCount: 0,
    linkCount: 0,

    async open({ transport, types, icons, readOnly }) {
      get().close()
      const byId = Object.fromEntries(types.map((t) => [t.id, t]))
      const look = {
        color: (id: string) => (byId[id] ? CATEGORY_COLORS[byId[id]!.category] : UNKNOWN_COLOR),
        icon: (id: string) => icons[id] ?? '',
      }
      const graph = newGraph()
      const engine = new GraphEngine(transport, {
        onChange: sync,
        onNotice: (n) => set({ notice: { ...n, n: ++noticeN } }),
        // la selección sobrevive al paso de id provisional a definitivo (F1-10)
        onIdMap: (map) => {
          const ids = get().selection.map((id) => map.get(id) ?? id)
          const edit = get().editing
          set({ selection: [...new Set(ids)], editing: edit ? (map.get(edit) ?? edit) : null })
        },
      })
      engine.model.listener = attachMirror(engine.model, graph, () => look)
      set({ phase: 'loading', graph, engine, readOnly, types: byId, selection: [], editing: null, notice: null })
      try {
        await engine.load()
        if (get().engine === engine) set({ phase: 'ready' })
      } catch {
        if (get().engine === engine) set({ phase: 'error' })
      }
    },

    close() {
      const { engine } = get()
      engine?.moves.dispose()
      if (engine) engine.model.listener = null
      set({ phase: 'idle', engine: null, selection: [], editing: null, canUndo: false, canRedo: false, pending: 0 })
    },

    select(ids, mode = 'replace') {
      const cur = get().selection
      if (mode === 'replace') return set({ selection: [...new Set(ids)] })
      if (mode === 'add') return set({ selection: [...new Set([...cur, ...ids])] })
      const s = new Set(cur)
      for (const id of ids) {
        if (!s.delete(id)) s.add(id)
      }
      set({ selection: [...s] })
    },

    startEdit(id) {
      if (id && !mutating()) return
      set({ editing: id })
    },

    create(typeId, x, y) {
      const e = mutating()
      const t = get().types[typeId]
      if (!e || !t) return null
      const tmp = uuidv7()
      if (!e.submit([opAddEntities([{ tmp_id: tmp, type_id: typeId, value: t.sample_value, x, y }])])) return null
      set({ selection: [tmp] })
      return tmp
    },

    setValue(id, value) {
      const e = mutating()
      const cur = e?.model.entities.get(id)
      set({ editing: null })
      const v = value.trim()
      if (!e || !cur || !v || v === cur.value) return
      e.submit([opUpdateEntity(id, { value: v })])
    },

    deleteSelection() {
      const e = mutating()
      const ids = get().selection
      if (!e || !ids.length) return
      if (e.submit([opDelete(ids)])) set({ selection: [] })
    },

    linkSelected() {
      const [a, b] = get().selection
      if (a && b) get().linkBetween(a, b)
    },

    linkBetween(a, b) {
      const e = mutating()
      if (!e || a === b) return
      e.submit([opAddLinks([{ tmp_id: uuidv7(), source_id: a, target_id: b }])])
    },

    togglePin() {
      const e = mutating()
      const ents = get()
        .selection.map((id) => e?.model.entities.get(id))
        .filter((x) => x !== undefined)
      if (!e || !ents.length) return
      const pin = ents.some((x) => !x.pinned)
      const ops = ents.filter((x) => x.pinned !== pin).map((x) => opUpdateEntity(x.id, { pinned: pin }))
      if (ops.length) e.submit(ops)
    },

    undo() {
      if (mutating()) void get().engine!.undo()
    },
    redo() {
      if (mutating()) void get().engine!.redo()
    },
    dismissNotice() {
      set({ notice: null })
    },
  }
})
