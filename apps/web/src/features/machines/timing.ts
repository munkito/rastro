/** Temporizadores puros, sin React: se prueban con relojes falsos. */

export interface Throttled {
  (): void
  cancel(): void
}

/** Como mucho una llamada cada `ms`: la primera va al momento y las del intervalo se juntan en una al final. */
export function throttle(fn: () => void, ms: number): Throttled {
  let last = -Infinity
  let timer: ReturnType<typeof setTimeout> | null = null
  const fire = () => {
    timer = null
    last = Date.now()
    fn()
  }
  const t = (() => {
    if (timer) return
    const wait = last + ms - Date.now()
    if (wait <= 0) fire()
    else timer = setTimeout(fire, wait)
  }) as Throttled
  t.cancel = () => {
    if (timer) clearTimeout(timer)
    timer = null
  }
  return t
}

export interface Debounced<A extends unknown[]> {
  (...args: A): void
  cancel(): void
  flush(): void
}

/** Llama `ms` después de la última llamada, con sus argumentos. */
export function debounce<A extends unknown[]>(fn: (...args: A) => void, ms: number): Debounced<A> {
  let timer: ReturnType<typeof setTimeout> | null = null
  let pending: A | null = null
  const run = () => {
    timer = null
    const args = pending
    pending = null
    if (args) fn(...args)
  }
  const d = ((...args: A) => {
    pending = args
    if (timer) clearTimeout(timer)
    timer = setTimeout(run, ms)
  }) as Debounced<A>
  d.cancel = () => {
    if (timer) clearTimeout(timer)
    timer = null
    pending = null
  }
  d.flush = () => {
    if (timer) clearTimeout(timer)
    run()
  }
  return d
}
