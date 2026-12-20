import { useCallback, useState } from 'react'

/**
 * Llamada a la API con estado propio (cargando y error) y **sin** caché de react-query.
 * Se usa donde la petición lleva un secreto (el token de un servidor): `useMutation` guarda
 * `variables` en la caché de mutaciones y el token no debe quedar ahí.
 */
export function useAction<A extends unknown[], R>(fn: (...args: A) => Promise<R>) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const run = useCallback(
    async (...args: A): Promise<{ ok: true; value: R } | { ok: false }> => {
      setPending(true)
      setError(null)
      try {
        return { ok: true, value: await fn(...args) }
      } catch (e) {
        setError(e)
        return { ok: false }
      } finally {
        setPending(false)
      }
    },
    [fn],
  )
  const reset = useCallback(() => setError(null), [])
  return { run, pending, error, reset }
}
