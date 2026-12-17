import { useEffect, useRef, useState } from 'react'

/**
 * Lleva el foco al primer control con `aria-invalid` del formulario.
 * `request()` se llama al enviar con errores; `serverIssues` fuerza lo mismo
 * cuando llegan errores del servidor.
 */
export function useFocusFirstInvalid(serverIssues: unknown = null) {
  const ref = useRef<HTMLFormElement>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (tick === 0 && !serverIssues) return
    ref.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [tick, serverIssues])
  return { ref, request: () => setTick((n) => n + 1) }
}
