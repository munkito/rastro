import { useEffect, useMemo, useRef, useState } from 'react'
import { validateMachine } from './api'
import type { ValidateResult } from './api'
import { debounce } from './timing'

/** Espera tras la última pulsación antes de validar (F5-06). */
export const VALIDATE_MS = 400

export type ValidationState =
  | { phase: 'idle' }
  | { phase: 'validating'; last: ValidateResult | null }
  | { phase: 'done'; result: ValidateResult }
  | { phase: 'error'; last: ValidateResult | null }

/**
 * Valida el YAML con `POST /api/machines/validate` 400 ms después de dejar de escribir. Una respuesta que llega
 * tarde (ya se pidió otra) se descarta y la petición anterior se aborta. Con `enabled` en falso no valida.
 */
export function useLiveValidation(yaml: string, enabled = true): ValidationState {
  const [state, setState] = useState<ValidationState>({ phase: 'idle' })
  const last = useRef<ValidateResult | null>(null)
  const ctrl = useRef<AbortController | null>(null)
  const seq = useRef(0)

  const run = useMemo(
    () =>
      debounce((text: string) => {
        ctrl.current?.abort()
        const c = new AbortController()
        ctrl.current = c
        const my = ++seq.current
        validateMachine(text, c.signal).then(
          (r) => {
            if (my !== seq.current) return
            last.current = r
            setState({ phase: 'done', result: r })
          },
          () => {
            if (my !== seq.current || c.signal.aborted) return
            setState({ phase: 'error', last: last.current })
          },
        )
      }, VALIDATE_MS),
    [],
  )

  useEffect(() => {
    if (!enabled) return
    // lo que llegue de una petición anterior ya no vale: se invalida al teclear
    seq.current++
    setState({ phase: 'validating', last: last.current })
    run(yaml)
  }, [yaml, enabled, run])

  useEffect(
    () => () => {
      run.cancel()
      ctrl.current?.abort()
    },
    [run],
  )
  return state
}
