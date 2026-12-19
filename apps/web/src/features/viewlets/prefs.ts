/**
 * Preferencias del usuario en un grafo (F3b-B2): GET/PUT /api/graphs/{id}/prefs. Se guarda el documento
 * entero (gana el último); este módulo conserva lo que no conoce (filtros, colecciones) al guardar.
 */
import { api } from '@/lib/api'
import type { Scale } from './scale'

export type ViewletKind = 'degree_in' | 'degree_out' | 'degree' | 'weight' | 'pagerank' | 'betweenness' | 'community' | 'view'
export interface CustomView {
  name: string
  property: string
  scale: Scale
  size: boolean
  color: boolean
}
export interface ActiveViewlet {
  kind: ViewletKind
  /** Nombre de la vista propia, si `kind` es `view`. */
  view: string | null
}
export interface Prefs {
  views?: CustomView[]
  viewlet?: ActiveViewlet | null
  /** Filtros con nombre (F3b-B2): el borrador del diálogo tal cual. */
  filters?: { name: string; filter: unknown }[]
  /** Colecciones (F3b-B5): umbral y desagrupadas (claves `col:…` y entidades sacadas a mano `e:<id>`). */
  collections?: { threshold: number; ungrouped: string[] }
  [key: string]: unknown
}

export const MAX_VIEWS = 20
export const MAX_NAME = 80
const SAVE_DELAY_MS = 600

let current: { graphId: string; data: Prefs } | null = null
const loaded = new Set<(graphId: string, p: Prefs) => void>()
/** Otros módulos (colecciones, filtros) leen su parte cuando llegan las preferencias del grafo, o en el acto si ya llegaron. */
export function onPrefsLoaded(fn: (graphId: string, p: Prefs) => void): () => void {
  loaded.add(fn)
  if (current) fn(current.graphId, current.data)
  return () => loaded.delete(fn)
}
let timer: ReturnType<typeof setTimeout> | null = null

export async function loadPrefs(graphId: string): Promise<Prefs> {
  const r = await api<{ data: Prefs }>(`/graphs/${encodeURIComponent(graphId)}/prefs`)
  current = { graphId, data: r.data ?? {} }
  for (const fn of loaded) fn(graphId, current.data)
  return current.data
}

/** Cambia una parte y guarda al poco (varias seguidas, un solo PUT). Los errores no rompen la vista. */
export function savePrefs(graphId: string, patch: Partial<Prefs>): void {
  if (!current || current.graphId !== graphId) current = { graphId, data: {} }
  current.data = { ...current.data, ...patch }
  if (timer) clearTimeout(timer)
  const snapshot = current
  timer = setTimeout(() => {
    timer = null
    void api(`/graphs/${encodeURIComponent(snapshot.graphId)}/prefs`, { method: 'PUT', body: snapshot.data }).catch(() => undefined)
  }, SAVE_DELAY_MS)
}

/** Al salir del grafo: lo pendiente se envía ya, no se pierde. */
export function forgetPrefs(): void {
  if (timer && current) {
    clearTimeout(timer)
    void api(`/graphs/${encodeURIComponent(current.graphId)}/prefs`, { method: 'PUT', body: current.data }).catch(() => undefined)
  }
  timer = null
  current = null
}
