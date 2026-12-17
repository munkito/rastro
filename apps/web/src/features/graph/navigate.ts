import { useGraphStore } from './store'

export type Dir = 'up' | 'down' | 'left' | 'right'

export const DIR_OF_KEY: Record<string, Dir> = { arrowup: 'up', arrowdown: 'down', arrowleft: 'left', arrowright: 'right' }

interface P {
  id: string
  x: number
  y: number
}

/**
 * Vecino más cercano en una dirección, sobre posiciones de pantalla (y hacia abajo). Se prefiere
 * el que cae dentro de un cono de 45° y, si no hay, el más cercano con la componente correcta.
 * Sin origen devuelve el nodo más cercano a `ref`.
 */
export function nearestInDirection(points: Iterable<P>, from: P | null, dir: Dir | null, ref: { x: number; y: number }): string | null {
  let best: string | null = null
  let bestScore = Infinity
  let fallback: string | null = null
  let fallbackScore = Infinity
  for (const p of points) {
    if (from && p.id === from.id) continue
    if (!from || !dir) {
      const d = Math.hypot(p.x - ref.x, p.y - ref.y)
      if (d < bestScore) [best, bestScore] = [p.id, d]
      continue
    }
    const dx = p.x - from.x
    const dy = p.y - from.y
    const along = dir === 'right' ? dx : dir === 'left' ? -dx : dir === 'down' ? dy : -dy
    const across = Math.abs(dir === 'left' || dir === 'right' ? dy : dx)
    if (along <= 0) continue
    const score = along + 2 * across
    if (across <= along) {
      if (score < bestScore) [best, bestScore] = [p.id, score]
    } else if (score < fallbackScore) [fallback, fallbackScore] = [p.id, score]
  }
  return best ?? fallback
}

/** Pasa al enlace siguiente (+1) o anterior (-1) de la entidad activa; con 0 enlaces no hace nada. */
export function cycleLink(step: 1 | -1): boolean {
  const st = useGraphStore.getState()
  const m = st.engine?.model
  const node = st.anchor ?? st.selection[st.selection.length - 1]
  if (!m || !node) return false
  const ids = [...m.linkIdsOf(node)].filter((id) => m.links.has(id)).sort()
  if (!ids.length) return false
  const at = st.linkSel.length === 1 ? ids.indexOf(st.linkSel[0]!) : -1
  const next = at < 0 ? (step === 1 ? 0 : ids.length - 1) : (at + step + ids.length) % ids.length
  st.selectLinks([ids[next]!])
  return true
}
