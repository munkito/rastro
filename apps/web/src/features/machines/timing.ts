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

/** Cuenta atrás en llano: `{ key, n, h, m }` con la clave de `machines.prompt.left_*` (segundos < 1 min, minutos hacia arriba). */
export function remaining(ms: number): { key: 'now' | 's' | 'min' | 'h' | 'h_exact'; n: number; h: number; m: number } {
  const s = Math.ceil(ms / 1000)
  if (s <= 0) return { key: 'now', n: 0, h: 0, m: 0 }
  if (s < 60) return { key: 's', n: s, h: 0, m: 0 }
  const min = Math.ceil(s / 60)
  if (min < 60) return { key: 'min', n: min, h: 0, m: 0 }
  return { key: min % 60 ? 'h' : 'h_exact', n: min, h: Math.floor(min / 60), m: min % 60 }
}
