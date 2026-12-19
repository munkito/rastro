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
  [key: string]: unknown
}

export const MAX_VIEWS = 20
export const MAX_NAME = 80
const SAVE_DELAY_MS = 600

let current: { graphId: string; data: Prefs } | null = null
let timer: ReturnType<typeof setTimeout> | null = null

export async function loadPrefs(graphId: string): Promise<Prefs> {
  const r = await api<{ data: Prefs }>(`/graphs/${encodeURIComponent(graphId)}/prefs`)
  current = { graphId, data: r.data ?? {} }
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
