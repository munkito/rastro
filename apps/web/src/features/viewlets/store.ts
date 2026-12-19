/**
 * Viewlet activo (F3b-B4): calcula los valores (métrica o propiedad), los convierte en aspecto y se lo da al
 * espejo del grafo. Las métricas caras van al worker; un cálculo que llega tarde (ya se pidió otro) se descarta.
 */
import { create } from 'zustand'
import { useTheme } from '@/app/theme'
import { useViewStore } from '../analysis/viewStore'
import { setStyleSource, type NodeStyle } from '../graph/mirror'
import { useGraphStore } from '../graph/store'
import type { GraphModel } from '../graph/sync/model'
import { computeMetric, type MetricKind } from '../metrics/metrics'
import { metricInput, runMetric } from '../metrics/runMetric'
import { savePrefs, type ActiveViewlet, type CustomView } from './prefs'
import { styleFor, type Legend, type Scale } from './scale'

interface ViewletState {
  graphId: string | null
  active: ActiveViewlet | null
  views: CustomView[]
  legend: Legend | null
  busy: boolean
  error: boolean
}
export const useViewletStore = create<ViewletState>(() => ({ graphId: null, active: null, views: [], legend: null, busy: false, error: false }))

/** Las métricas de cola larga se ven mejor en logarítmica; el peso (0 a 100) y los grados, en lineal. */
const SCALE: Record<MetricKind, Scale> = {
  degree_in: 'linear',
  degree_out: 'linear',
  degree: 'linear',
  weight: 'linear',
  pagerank: 'log',
  betweenness: 'log',
  community: 'linear',
}
const CHEAP: ReadonlySet<MetricKind> = new Set(['degree_in', 'degree_out', 'degree', 'weight'])

let token = 0

/** Valor numérico de una propiedad (número, o texto que lo sea); si no lo es, sin valor. */
export function numeric(v: unknown): number {
  if (typeof v === 'number') return v
  if (typeof v === 'string' && v.trim() !== '') return Number(v.replace(',', '.'))
  return Number.NaN
}

/** Nombres de propiedad con algún valor numérico en el grafo, para crear vistas. */
export function numericProperties(model: GraphModel): string[] {
  const out = new Set<string>()
  for (const e of model.entities.values())
    for (const [k, v] of Object.entries(e.properties ?? {})) if (Number.isFinite(numeric(v))) out.add(k)
  return [...out].sort()
}

function apply(styles: Map<string, NodeStyle> | null): void {
  setStyleSource(styles ? (id) => styles.get(id) : null)
  useGraphStore.getState().restyle()
}

/** Activa un viewlet (o lo quita con `null`) y lo recuerda en las preferencias del grafo. */
export async function setViewlet(next: ActiveViewlet | null, remember = true): Promise<void> {
  const st = useViewletStore.getState()
  if (remember && st.graphId) savePrefs(st.graphId, { viewlet: next })
  useViewletStore.setState({ active: next })
  await recompute()
}

/** Vuelve a calcular el viewlet activo (tras cambiar el grafo o lo oculto). */
export async function recompute(): Promise<void> {
  const my = ++token
  const { active, views } = useViewletStore.getState()
  const model = useGraphStore.getState().engine?.model
  if (!active || !model) {
    apply(null)
    useViewletStore.setState({ legend: null, busy: false, error: false })
    return
  }
  // las métricas se calculan sobre lo visible (plan de F3b, decisión 1)
  const hidden = useViewStore.getState().hidden
  const input = metricInput(model, hidden)
  useViewletStore.setState({ busy: true, error: false })
  try {
    let values: Map<string, number>
    let scale: Scale = 'linear'
    let view: CustomView | undefined
    if (active.kind === 'view') {
      view = views.find((v) => v.name === active.view)
      if (!view) throw new Error('missing view')
      values = new Map()
      for (const n of input.nodes) values.set(n.id, numeric(model.entities.get(n.id)?.properties?.[view.property]))
      scale = view.scale
    } else {
      values = CHEAP.has(active.kind) ? computeMetric(active.kind, input) : await runMetric(active.kind, input)
      scale = SCALE[active.kind]
    }
    if (my !== token) return
    const r = styleFor(values, { scale, categorical: active.kind === 'community', theme: useTheme.getState().theme })
    // una vista propia puede cambiar solo el tamaño o solo el color
    const styles = new Map<string, NodeStyle>()
    for (const [id, st] of r.styles) styles.set(id, view ? { factor: view.size ? st.factor : 1, ...(view.color ? { color: st.color } : {}) } : st)
    apply(styles)
    useViewletStore.setState({ legend: r.legend, busy: false })
  } catch {
    if (my !== token) return
    apply(null)
    useViewletStore.setState({ legend: null, busy: false, error: true })
  }
}

export function saveViews(views: CustomView[]): void {
  const id = useViewletStore.getState().graphId
  useViewletStore.setState({ views })
  if (id) savePrefs(id, { views })
}

/** Al salir del grafo: aspecto normal y nada pendiente. */
export function resetViewlets(): void {
  token++
  setStyleSource(null)
  useViewletStore.setState({ graphId: null, active: null, views: [], legend: null, busy: false, error: false })
}
