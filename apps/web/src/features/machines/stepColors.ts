/**
 * Colores por paso (F5-24, DESIGN_SYSTEM §17.1). Las entidades que produce cada paso de la ejecución abierta llevan
 * un halo del color de su paso mientras el panel está abierto y hasta 60 s después del final, con un fundido de
 * 300 ms al quitarlo (sin fundido con movimiento reducido). Se pinta con `setStyleSource('machine')`, como los
 * viewlets: solo vista, sin operaciones.
 */
import type { Theme } from '@/app/theme'
import { setStyleSource } from '@/features/graph/mirror'
import { useGraphStore } from '@/features/graph/store'

/** Los mismos valores que `--step-1` … `--step-6` en `ui/tokens.css` (sigma necesita colores, no variables). */
export const STEP_COLORS: Record<Theme, readonly string[]> = {
  dark: ['#5eead4', '#bac5fd', '#fca055', '#df46f7', '#a3e635', '#3fbff8'],
  light: ['#0f766e', '#4f46e5', '#c5420c', '#a21caf', '#49760e', '#02527d'],
}
export const HALO_ALPHA = 0.85
/** Cuánto siguen los colores tras el final de la ejecución. */
export const HOLD_MS = 60_000
export const FADE_MS = 300
const FADE_FRAMES = 6

/** Color del paso con índice `index` (el paso n.º index + 1); vuelve a empezar a partir del séptimo. */
export const stepColor = (index: number, theme: Theme): string => STEP_COLORS[theme][((index % 6) + 6) % 6]!

/** La variable CSS del paso, para el número del panel (cambia sola con el tema). */
export const stepVar = (index: number): string => `var(--step-${(((index % 6) + 6) % 6) + 1})`

export function withAlpha(hex: string, alpha: number): string {
  const n = (i: number) => parseInt(hex.slice(i, i + 2), 16)
  return `rgba(${n(1)},${n(3)},${n(5)},${Math.round(alpha * 1000) / 1000})`
}

/** Color del halo de cada entidad: el del último paso que la produjo. */
export function haloMap(produced: Record<number, string[]>, theme: Theme, alpha: number): Map<string, string> {
  const out = new Map<string, string>()
  const order = Object.keys(produced).map(Number).filter(Number.isInteger).sort((a, b) => a - b)
  for (const i of order) {
    const color = withAlpha(stepColor(i, theme), alpha)
    for (const id of produced[i] ?? []) out.set(id, color)
  }
  return out
}

export interface HaloInput {
  open: boolean
  /** Cuándo terminó la ejecución (ms) o `null` si sigue. */
  finishedAt: number | null
  produced: Record<number, string[]>
  theme: Theme
}

interface Deps {
  apply(halos: Map<string, string> | null): void
  reducedMotion(): boolean
  now(): number
}

/** Decide cuándo se ven los halos y los quita a su hora. `apply` recibe el mapa o `null` para quitarlos. */
export function createStepColors(deps: Deps) {
  let input: HaloInput | null = null
  let shown = false
  let hold: ReturnType<typeof setTimeout> | null = null
  let fade: ReturnType<typeof setTimeout> | null = null

  const clear = () => {
    if (hold) clearTimeout(hold)
    if (fade) clearTimeout(fade)
    hold = fade = null
  }
  const hide = () => {
    clear()
    if (!shown || !input) {
      if (shown) deps.apply(null)
      shown = false
      return
    }
    if (deps.reducedMotion()) {
      shown = false
      deps.apply(null)
      return
    }
    const from = input
    let frame = 1
    const tick = () => {
      if (frame >= FADE_FRAMES) {
        fade = null
        shown = false
        deps.apply(null)
        return
      }
      deps.apply(haloMap(from.produced, from.theme, HALO_ALPHA * (1 - frame / FADE_FRAMES)))
      frame++
      fade = setTimeout(tick, FADE_MS / FADE_FRAMES)
    }
    tick()
  }

  return {
    update(next: HaloInput) {
      input = next
      const left = next.finishedAt === null ? Infinity : next.finishedAt + HOLD_MS - deps.now()
      const visible = next.open && left > 0 && Object.keys(next.produced).length > 0
      if (!visible) {
        if (shown || hold || fade) hide()
        else if (!shown) deps.apply(null)
        return
      }
      clear()
      shown = true
      deps.apply(haloMap(next.produced, next.theme, HALO_ALPHA))
      if (Number.isFinite(left)) hold = setTimeout(hide, left)
    },
    dispose() {
      clear()
      shown = false
      deps.apply(null)
    },
  }
}

/** Aplica los halos al espejo del grafo (fuente `machine`, que no pisa la de «Ver por»). */
export function applyHalos(halos: Map<string, string> | null): void {
  setStyleSource(halos && halos.size ? (id) => (halos.has(id) ? { factor: 1, halo: halos.get(id)! } : undefined) : null, 'machine')
  useGraphStore.getState().restyle()
}

export const prefersReducedMotion = () =>
  typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
