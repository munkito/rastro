import { useEffect, useMemo, useState } from 'react'
import { hasUntrusted, parsePaste } from './detect'
import type { Detector, ParseResult } from './detect'
import { parsePasteSafe } from './pasteSafe'

const EMPTY: ParseResult = { items: [], ignored: 0, duplicates: 0 }

/**
 * Vista previa del pegado. Solo con detectores del núcleo se calcula al renderizar; con alguno de un
 * paquete instalado, en el worker (`parsePasteSafe`), y `pending` dice que aún no hay resultado.
 */
export function usePasteParse(text: string, detectors: readonly Detector[], hasPhrase: boolean) {
  const slow = hasUntrusted(detectors)
  const fast = useMemo(() => (slow ? EMPTY : parsePaste(text, detectors, hasPhrase)), [slow, text, detectors, hasPhrase])
  const [async, setAsync] = useState<{ text: string; r: ParseResult; degraded: boolean } | null>(null)
  useEffect(() => {
    if (!slow) return
    let live = true
    void parsePasteSafe(text, detectors, hasPhrase).then((s) => {
      if (live) setAsync({ text, r: s.result, degraded: s.degraded })
    })
    return () => {
      live = false
    }
  }, [slow, text, detectors, hasPhrase])
  if (!slow) return { r: fast, pending: false, degraded: false }
  const fresh = async !== null && async.text === text
  return { r: fresh ? async.r : EMPTY, pending: !fresh && text.trim() !== '', degraded: fresh && async.degraded }
}
