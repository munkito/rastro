import { create } from 'zustand'
import type { Direction } from './layoutCompute'

/** Aviso de la última acción de análisis, para la barra de estado del lienzo. */
export type AnalysisNote = { code: 'path'; hops: number } | { code: 'no_path' } | { code: 'selected'; count: number } | { code: 'filtered'; count: number }

/** Qué paneles de análisis están abiertos y la dirección elegida para los layouts por capas. */
export interface Panels {
  search: boolean
  filter: boolean
  hops: boolean
  direction: Direction
  note: AnalysisNote | null
  set(p: Partial<Omit<Panels, 'set'>>): void
}

export const usePanels = create<Panels>((set) => ({
  search: false,
  filter: false,
  hops: false,
  direction: 'AUTO',
  note: null,
  set: (p) => set(p),
}))
