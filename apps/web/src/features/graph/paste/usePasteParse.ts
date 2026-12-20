import { useEffect, useMemo, useState } from 'react'
import { hasUntrusted, parsePaste } from './detect'
import type { Detector, ParseResult } from './detect'
import { isOverBudget, parsePasteSafe } from './pasteSafe'

const EMPTY: ParseResult = { items: [], ignored: 0, duplicates: 0 }
/** Espera antes de lanzar el worker: mientras se teclea no arranca uno por tecla. */
export const PREVIEW_WAIT_MS = 200

interface Done {
  text: string
  detectors: readonly Detector[]
  hasPhrase: boolean
  r: ParseResult
  degraded: boolean
}

/**
 * Vista previa del pegado. Solo con detectores del núcleo se calcula al renderizar; con alguno de un
 * paquete instalado, en el worker (`parsePasteSafe`) tras `PREVIEW_WAIT_MS`, cancelando el trabajo
 * anterior al cambiar la entrada. `pending` dice que aún no hay resultado para esta entrada.
 */
export function usePasteParse(text: string, detectors: readonly Detector[], hasPhrase: boolean) {
  const slow = hasUntrusted(detectors)
  const fast = useMemo(() => (slow ? EMPTY : parsePaste(text, detectors, hasPhrase)), [slow, text, detectors, hasPhrase])
  const [done, setDone] = useState<Done | null>(null)
  useEffect(() => {
    if (!slow || !text.trim()) return
    const ctl = new AbortController()
    const run = () =>
      parsePasteSafe(text, detectors, hasPhrase, ctl.signal)
        .then((s) => setDone({ text, detectors, hasPhrase, r: s.result, degraded: s.degraded }))
        .catch(() => {
          /* cancelado: llegó otra entrada */
        })
    const h = setTimeout(run, isOverBudget(detectors) ? 0 : PREVIEW_WAIT_MS)
    return () => {
      clearTimeout(h)
      ctl.abort()
    }
  }, [slow, text, detectors, hasPhrase])
  if (!slow) return { r: fast, pending: false, degraded: false }
  const fresh = done !== null && done.text === text && done.detectors === detectors && done.hasPhrase === hasPhrase
  return { r: fresh ? done.r : EMPTY, pending: !fresh && text.trim() !== '', degraded: fresh && done.degraded }
}
