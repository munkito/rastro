import type Graph from 'graphology'
import { create } from 'zustand'
import type { EntityType } from '@/lib/catalog.generated'
import { CATEGORY_COLORS, UNKNOWN_COLOR } from './catalog'
import { attachMirror, newGraph } from './mirror'
import { GraphEngine } from './sync/engine'
import type { Notice, SyncStatus } from './sync/engine'
import { opAddEntities, opAddLinks, opDelete, opUpdateEntity, opUpdateLink } from './sync/ops'
import { buildDetectors, FALLBACK_TYPE, gridPositions, hasUntrusted, parsePaste, spacingFor } from './paste/detect'
import { parsePasteSafe } from './paste/pasteSafe'
import { avoidOverlap } from './paste/placement'
import type { Detector, ParseResult } from './paste/detect'
import { uuidv7 } from './sync/uuid7'
import type { Entity, Link, NewEntity, Transport } from './sync/types'

export interface OpenOptions {
  transport: Transport
  types: EntityType[]
  icons: Record<string, string>
  readOnly: boolean
}

/** Avisos del motor y los propios del cliente (pegar y fijar no son errores). */
export type StoreNotice =
  | Notice
  | { code: 'pasted'; created: number; merged: number; duplicates: number; ignored: number; degraded?: boolean }
  | { code: 'pinned' }
  | { code: 'entity_missing' }
  | { code: 'collection_opened'; count: number }

/** Cuántas entidades caben en una operación `add_entities` (docs/api/F1.md §3.1). */
export const PASTE_CHUNK = 5000
/** Pasado este tiempo, un pegado en el worker enseña «Analizando…». */
export const PASTE_BUSY_MS = 300

export interface GraphStore {
  phase: 'idle' | 'loading' | 'ready' | 'error'
  graph: Graph
  engine: GraphEngine | null
  readOnly: boolean
  types: Record<string, EntityType>
  /** En orden de selección: el primero es el origen al enlazar. */
  selection: string[]
  /** Enlaces seleccionados (aparte de las entidades). */
  linkSel: string[]
  /** Entidad activa del teclado: la última que se marcó. Sobrevive a seleccionar uno de sus enlaces. */
  anchor: string | null
  /** «Modo selección» (táctil): arrastrar el fondo dibuja un rectángulo en vez de mover la vista. */
  selectMode: boolean
  setSelectMode(on: boolean): void
  /** Sube en cada cambio del modelo: lo que depende del contenido (lista, detalle) se recalcula. */
  rev: number
  detectors: Detector[]
  hasPhrase: boolean
  editing: string | null
  canUndo: boolean
  canRedo: boolean
  pending: number
  sync: SyncStatus
  notice: (StoreNotice & { n: number }) | null
  /** Petición al lienzo de encuadrar estas entidades (un pegado que se apartó fuera de la vista). */
  focusRequest: { ids: string[]; n: number } | null
  /** Petición al lienzo de encuadrar todo (tras colocar lo importado); cuenta cada petición. */
  fitRequest: number
  /** El usuario movió o acercó la vista a mano desde el último encuadre (las machines no la reencuadran entonces). */
  viewMoved: boolean
  /** Entidades recién llegadas de un transform: el lienzo las resalta 600 ms (DESIGN_SYSTEM §6). */
  pulse: { ids: string[]; n: number } | null
  /** Trae del servidor lo que aplicó un transform (ADR 0004) y resalta lo nuevo. */
  refreshFromServer(): Promise<void>
  entityCount: number
  linkCount: number
  open(o: OpenOptions): Promise<void>
  close(): void
  /** Reaplica el aspecto de los nodos (lo llama el viewlet al cambiar). */
  restyle(): void
  select(ids: string[], mode?: 'replace' | 'toggle' | 'add'): void
  selectLinks(ids: string[], mode?: 'replace' | 'toggle' | 'add'): void
  selectAll(): void
  /** Cambios de campos sobre varias entidades como una sola acción (un deshacer). */
  patchEntities(ids: string[], set: Partial<Entity>): void
  patchLinks(ids: string[], set: Partial<Link>): void
  /** Pegar texto (F1-07): detecta tipos, coloca en rejilla y envía en lotes. */
  /** Con detectores de paquetes instalados el análisis es asíncrono (worker con presupuesto). */
  pasteText(text: string, center: { x: number; y: number }): Promise<ParseResult | null>
  /** Un pegado tarda más de `PASTE_BUSY_MS`: la interfaz muestra «Analizando…». */
  pasting: boolean
  flash(n: StoreNotice): void
  /** Arrastre de una entidad: una fijada no se mueve y se avisa (una vez cada 2,5 s). Devuelve si se movió. */
  moveNode(id: string, x: number, y: number): boolean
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
/** Altas del último pegado que aún esperan al servidor: distingue las nuevas de las fundidas con existentes. */
let pasteWatch: { n: number; ids: Set<string>; total: number; merged: number; duplicates: number; ignored: number; degraded: boolean } | null = null
let pasteQueue: Promise<unknown> = Promise.resolve()
let pasteActive = 0
let lastPinNotice = 0
const PIN_NOTICE_MS = 2500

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
      rev: get().rev + 1,
      // una selección no puede quedarse apuntando a lo que ya no existe
      selection: get().selection.filter((id) => e.model.entities.has(id)),
      linkSel: get().linkSel.filter((id) => e.model.links.has(id)),
      editing: get().editing && e.model.entities.has(get().editing!) ? get().editing : null,
      anchor: get().anchor && e.model.entities.has(get().anchor!) ? get().anchor : null,
    })
  }
  const countMerged = (merged: ReadonlySet<string>) => {
    const w = pasteWatch
    if (!w || get().notice?.n !== w.n) return
    let hit = 0
    for (const id of merged) if (w.ids.delete(id)) hit++
    if (!hit) return
    w.merged += hit
    set({ notice: { code: 'pasted', created: w.total - w.merged, merged: w.merged, duplicates: w.duplicates, ignored: w.ignored, degraded: w.degraded, n: w.n } })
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
    linkSel: [],
    anchor: null,
    focusRequest: null,
    fitRequest: 0,
    viewMoved: false,
    pulse: null,
    selectMode: false,
    rev: 0,
    detectors: [],
    pasting: false,
    hasPhrase: false,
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
        onIdMap: (map, merged) => {
          const ids = get().selection.map((id) => map.get(id) ?? id)
          const links = get().linkSel.map((id) => map.get(id) ?? id)
          const edit = get().editing
          const anchor = get().anchor
          set({
            selection: [...new Set(ids)], linkSel: [...new Set(links)], editing: edit ? (map.get(edit) ?? edit) : null,
            anchor: anchor ? (map.get(anchor) ?? anchor) : null,
          })
          countMerged(merged)
        },
      })
      engine.model.listener = attachMirror(engine.model, graph, () => look)
      set({
        phase: 'loading', graph, engine, readOnly, types: byId, selection: [], linkSel: [], anchor: null, editing: null, notice: null,
        detectors: buildDetectors(types), hasPhrase: FALLBACK_TYPE in byId,
      })
      try {
        await engine.load()
        if (get().engine === engine) set({ phase: 'ready' })
      } catch {
        if (get().engine === engine) set({ phase: 'error' })
      }
    },

    setSelectMode(on) {
      set({ selectMode: on })
    },

    restyle() {
      const l = get().engine?.model.listener as { restyle?: () => void } | null | undefined
      l?.restyle?.()
    },
    close() {
      pasteWatch = null
      const { engine } = get()
      engine?.moves.dispose()
      if (engine) engine.model.listener = null
      set({ phase: 'idle', engine: null, selection: [], linkSel: [], anchor: null, editing: null, canUndo: false, canRedo: false, pending: 0, focusRequest: null, pulse: null })
    },

    select(rawIds, mode = 'replace') {
      // un nodo de colección (F3b-B5) no es una entidad: no se selecciona
      const ids = rawIds.filter((id) => !id.startsWith('col:'))
      const cur = get().selection
      const anchor = ids.length ? ids[ids.length - 1]! : mode === 'replace' ? null : get().anchor
      if (mode === 'replace') return set({ selection: [...new Set(ids)], linkSel: [], anchor })
      if (mode === 'add') return set({ selection: [...new Set([...cur, ...ids])], anchor })
      const s = new Set(cur)
      for (const id of ids) {
        if (!s.delete(id)) s.add(id)
      }
      set({ selection: [...s], anchor: anchor && s.has(anchor) ? anchor : ([...s].pop() ?? null) })
    },

    selectLinks(ids, mode = 'replace') {
      const cur = get().linkSel
      // `anchor` se conserva: desde un enlace el teclado sigue en la entidad que lo origina
      if (mode === 'replace') return set({ linkSel: [...new Set(ids)], selection: [] })
      if (mode === 'add') return set({ linkSel: [...new Set([...cur, ...ids])] })
      const s = new Set(cur)
      for (const id of ids) {
        if (!s.delete(id)) s.add(id)
      }
      set({ linkSel: [...s] })
    },

    selectAll() {
      const m = get().engine?.model
      if (m) set({ selection: [...m.entities.keys()], linkSel: [...m.links.keys()] })
    },

    flash(n) {
      set({ notice: { ...n, n: ++noticeN } })
    },

    moveNode(id, x, y) {
      const e = get().engine
      if (!e) return false
      if (e.model.entities.get(id)?.pinned) {
        const now = Date.now()
        if (now - lastPinNotice > PIN_NOTICE_MS) get().flash({ code: 'pinned' })
        lastPinNotice = now
        return false
      }
      e.moveTo(id, x, y)
      return true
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
      set({ selection: [tmp], linkSel: [], anchor: tmp })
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
      // un enlace cuyo extremo se borra cae con la entidad: no se pide aparte
      const gone = new Set(ids)
      const links = get().linkSel.filter((id) => {
        const l = e?.model.links.get(id)
        return l && !gone.has(l.source_id) && !gone.has(l.target_id)
      })
      if (!e || !(ids.length || links.length)) return
      if (e.submit([opDelete(ids, links)])) set({ selection: [], linkSel: [] })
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

    patchEntities(ids, set) {
      const e = mutating()
      if (!e) return
      const ops = ids
        .map((id) => e.model.entities.get(id))
        .filter((x): x is Entity => x !== undefined)
        .filter((x) => (Object.keys(set) as (keyof Entity)[]).some((k) => JSON.stringify(x[k]) !== JSON.stringify(set[k])))
        .map((x) => opUpdateEntity(x.id, set))
      if (ops.length) e.submit(ops)
    },

    patchLinks(ids, set) {
      const e = mutating()
      if (!e) return
      const ops = ids.filter((id) => e.model.links.has(id)).map((id) => opUpdateLink(id, set))
      if (ops.length) e.submit(ops)
    },

    async pasteText(text, center) {
      const e = mutating()
      if (!e) return null
      const { detectors, hasPhrase } = get()
      let r: ParseResult
      let degraded = false
      if (hasUntrusted(detectors)) {
        // varios pegados en cola comparten el indicador: no se apaga entre uno y el siguiente
        pasteActive++
        const busy = setTimeout(() => set({ pasting: true }), PASTE_BUSY_MS)
        // en cola: dos pegados seguidos se aplican en el orden en que se hicieron
        const run = pasteQueue.then(() => parsePasteSafe(text, detectors, hasPhrase))
        pasteQueue = run.catch(() => undefined)
        try {
          const s = await run
          r = s.result
          degraded = s.degraded
        } finally {
          clearTimeout(busy)
          if (--pasteActive === 0) set({ pasting: false })
        }
        // el grafo se cerró o pasó a solo lectura mientras se analizaba
        if (get().engine !== e || !mutating()) return null
      } else r = parsePaste(text, detectors, hasPhrase)
      const spacing = spacingFor(r.items.map((it) => it.value))
      // la rejilla no tapa entidades que ya estaban en el grafo
      const grid = gridPositions(r.items.length, center.x, center.y, spacing)
      const pos = avoidOverlap(grid, e.model.entities.values(), spacing)
      const shifted = grid.length > 0 && (pos[0]!.x !== grid[0]!.x || pos[0]!.y !== grid[0]!.y)
      const news: NewEntity[] = r.items.map((it, i) => ({
        tmp_id: uuidv7(), type_id: it.typeId, value: it.value, x: pos[i]!.x, y: pos[i]!.y,
      }))
      const chunks = []
      for (let i = 0; i < news.length; i += PASTE_CHUNK) chunks.push(opAddEntities(news.slice(i, i + PASTE_CHUNK)))
      const ok = chunks.length === 0 || e.submit(chunks)
      if (ok && news.length) set({ selection: news.map((n) => n.tmp_id), linkSel: [], anchor: news[news.length - 1]!.tmp_id })
      // si el bloque se apartó, la cámara lo sigue para que no quede fuera de la vista
      if (ok && shifted) set({ focusRequest: { ids: news.map((n) => n.tmp_id), n: (get().focusRequest?.n ?? 0) + 1 } })
      const created = ok ? news.length : 0
      get().flash({ code: 'pasted', created, merged: 0, duplicates: r.duplicates, ignored: r.ignored, degraded })
      pasteWatch = { n: noticeN, ids: new Set(news.map((x) => x.tmp_id)), total: created, merged: 0, duplicates: r.duplicates, ignored: r.ignored, degraded }
      return r
    },

    async refreshFromServer() {
      const e = get().engine
      if (!e) return
      const before = new Set(e.model.entities.keys())
      await e.refresh()
      if (get().engine !== e) return
      const ids = [...e.model.entities.keys()].filter((id) => !before.has(id))
      if (ids.length) set({ pulse: { ids, n: (get().pulse?.n ?? 0) + 1 } })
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
