import type { GraphSigma } from './sigmaConfig'
import { useGraphStore } from './store'

interface Probe {
  /** Posición en pantalla (px del lienzo) del primer nodo cuya etiqueta es `value`. */
  screenOf(value: string): { x: number; y: number } | null
  /** Todas las posiciones en pantalla, por etiqueta. */
  allScreen(): Record<string, { x: number; y: number }>
  camera(): { x: number; y: number; ratio: number }
  /** Mueve la cámara sin animación (banco de fps). */
  setCamera(c: { x: number; y: number; ratio: number }): void
  /** Etiquetas de nodo que sigma dibuja ahora mismo. */
  labels(): string[]
  size(): { width: number; height: number }
  /** Estado del almacén que los E2E comprueban. */
  state(): { selection: string[]; linkSel: string[]; selectMode: boolean }
}

function enabled(): boolean {
  try {
    return localStorage.getItem('rastro.e2e') === '1'
  } catch {
    return false
  }
}

/**
 * Sonda para los E2E: solo existe si el navegador tiene `localStorage['rastro.e2e'] = '1'`. Expone
 * dónde dibuja sigma cada nodo para que las pruebas hagan clic con ratón real sobre ellos.
 */
export function installE2eHook(sigma: GraphSigma): () => void {
  if (!enabled()) return () => undefined
  const g = sigma.getGraph()
  const at = (id: string) => sigma.graphToViewport({ x: g.getNodeAttribute(id, 'x') as number, y: g.getNodeAttribute(id, 'y') as number })
  const probe: Probe = {
    screenOf(value) {
      const id = g.findNode((_, a) => a.label === value)
      return id ? at(id) : null
    },
    allScreen() {
      const out: Record<string, { x: number; y: number }> = {}
      g.forEachNode((id, a) => (out[a.label as string] = at(id)))
      return out
    },
    camera: () => sigma.getCamera().getState(),
    setCamera: (c) => sigma.getCamera().setState({ ...c, angle: 0 }),
    labels: () => {
      const r = (sigma as unknown as { labelRenderer?: { displayedNodeLabels?: Set<string> } }).labelRenderer
      return [...(r?.displayedNodeLabels ?? [])].map((id) => g.getNodeAttribute(id, 'label') as string)
    },
    size: () => sigma.getDimensions(),
    state: () => {
      const { selection, linkSel, selectMode } = useGraphStore.getState()
      return { selection, linkSel, selectMode }
    },
  }
  const w = window as unknown as { __rastro?: Probe }
  w.__rastro = probe
  return () => {
    if (w.__rastro === probe) delete w.__rastro
  }
}
