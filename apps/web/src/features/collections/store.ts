/**
 * Colecciones del grafo abierto (F3b-B5): qué se agrupa, qué desagrupó el usuario y cuál está abierta en el panel.
 * Es una vista: no crea operaciones. Se guarda por grafo y usuario en las preferencias.
 */
import i18n from 'i18next'
import { create } from 'zustand'
import { useViewStore } from '../analysis/viewStore'
import { useGraphStore } from '../graph/store'
import { savePrefs } from '../viewlets/prefs'
import { computeCollections, DEFAULT_THRESHOLD, type Collection } from './compute'
import { applyCollections, clearCollections, type Applied } from './layer'

export const THRESHOLD_MIN = 5
export const THRESHOLD_MAX = 500
/** Como mucho, desagrupadas recordadas (el servidor admite 1.000). */
const UNGROUPED_MAX = 1000

interface CollectionsState {
  graphId: string | null
  threshold: number
  /** Claves `col:…` desagrupadas del todo y `e:<id>` sacadas a mano de su colección. */
  ungrouped: string[]
  cols: Collection[]
  byKey: Map<string, Collection>
  applied: Applied
  /** Colección abierta en el panel. */
  open: string | null
}
const EMPTY: Applied = { members: new Set(), memberEdges: [] }
export const useCollections = create<CollectionsState>(() => ({
  graphId: null,
  threshold: DEFAULT_THRESHOLD,
  ungrouped: [],
  cols: [],
  byKey: new Map(),
  applied: EMPTY,
  open: null,
}))

const typeName = (id: string) => {
  const ty = useGraphStore.getState().types[id]
  return (i18n.language?.startsWith('en') ? ty?.display_name_en : ty?.display_name) ?? id
}
export const collectionLabel = (c: Collection) => i18n.t('collections.node_label', { count: c.members.length, type: typeName(c.type) })

/** Vuelve a calcular y a pintar las colecciones con el grafo, la selección, lo oculto y lo fijado de ahora. */
export function recomputeCollections(): void {
  const gs = useGraphStore.getState()
  const model = gs.engine?.model
  if (!model) return
  const { threshold, ungrouped } = useCollections.getState()
  const exclude = new Set<string>(gs.selection)
  for (const id of useViewStore.getState().hidden) exclude.add(id)
  for (const u of ungrouped) if (u.startsWith('e:')) exclude.add(u.slice(2))
  const nodes: { id: string; type: string }[] = []
  for (const e of model.entities.values()) {
    if (e.pinned) exclude.add(e.id)
    nodes.push({ id: e.id, type: e.type_id })
  }
  const edges = [...model.links.values()].map((l) => ({ source: l.source_id, target: l.target_id }))
  const cols = computeCollections(
    { nodes, edges },
    { threshold, exclude, ungrouped: new Set(ungrouped.filter((u) => u.startsWith('col:'))) },
  )
  // lo seleccionado que estaba dentro de una colección sale de ella: se dice, para que no parezca que aparece de la nada
  const before = useCollections.getState().applied.members
  const opened = gs.selection.filter((id) => before.has(id)).length
  const applied = applyCollections(gs.graph, cols, collectionLabel)
  if (opened) gs.flash({ code: 'collection_opened', count: opened })
  const byKey = new Map(cols.map((c) => [c.key, c]))
  const open = useCollections.getState().open
  useCollections.setState({ cols, byKey, applied, open: open && byKey.has(open) ? open : null })
}

function remember(): void {
  const { graphId, threshold, ungrouped } = useCollections.getState()
  if (graphId) savePrefs(graphId, { collections: { threshold, ungrouped } })
}
const addUngrouped = (items: string[]) => {
  const cur = useCollections.getState().ungrouped.filter((u) => !items.includes(u))
  useCollections.setState({ ungrouped: [...cur, ...items].slice(-UNGROUPED_MAX) })
}

/** Desagrupa del todo: los miembros vuelven al lienzo y la colección no se vuelve a formar. */
export function ungroupAll(key: string): void {
  addUngrouped([key])
  useCollections.setState({ open: null })
  remember()
  recomputeCollections()
}

/** Saca de la colección solo las entidades elegidas en el panel. */
export function ungroupSome(ids: string[]): void {
  addUngrouped(ids.map((id) => `e:${id}`))
  remember()
  recomputeCollections()
}

/** Olvida todo lo desagrupado a mano: se vuelven a formar las colecciones que toquen. */
export function regroupAll(): void {
  useCollections.setState({ ungrouped: [] })
  remember()
  recomputeCollections()
}

export function setThreshold(n: number): void {
  useCollections.setState({ threshold: Math.min(THRESHOLD_MAX, Math.max(THRESHOLD_MIN, Math.round(n))) })
  remember()
  recomputeCollections()
}

export function openCollection(key: string | null): void {
  useCollections.setState({ open: key })
}

export function resetCollections(): void {
  clearCollections(useGraphStore.getState().graph)
  useCollections.setState({
    graphId: null,
    threshold: DEFAULT_THRESHOLD,
    ungrouped: [],
    cols: [],
    byKey: new Map(),
    applied: EMPTY,
    open: null,
  })
}
