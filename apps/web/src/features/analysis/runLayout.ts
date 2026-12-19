import type { LayoutRequest } from './layoutCompute'
import type { Positions } from './layouts'

export type LayoutErrorCode = 'too_big' | 'failed'
export interface LayoutJob {
  /** Resuelve con las posiciones; rechaza con el código de error. */
  result: Promise<Positions>
  /** Para ForceAtlas2: resuelve con lo calculado hasta ahora. En los demás, no hace nada. */
  stop(): void
}

let worker: Worker | null = null
let nextId = 1
const make = () => new Worker(new URL('./layout.worker.ts', import.meta.url), { type: 'module' })

/** Lanza un layout en el Web Worker (uno compartido, creado al primer uso). */
export function runLayout(req: LayoutRequest, onProgress?: (done: number) => void): LayoutJob {
  worker ??= make()
  const w = worker
  const id = nextId++
  const result = new Promise<Positions>((resolve, reject) => {
    const onMsg = (ev: MessageEvent) => {
      const m = ev.data as { type: string; id: number; done?: number; positions?: [string, number, number][]; code?: LayoutErrorCode }
      if (m.id !== id) return
      if (m.type === 'progress') onProgress?.(m.done ?? 0)
      else {
        w.removeEventListener('message', onMsg)
        if (m.type === 'done') resolve(new Map((m.positions ?? []).map(([k, x, y]) => [k, { x, y }])))
        else reject(new Error(m.code ?? 'failed'))
      }
    }
    w.addEventListener('message', onMsg)
    w.addEventListener('error', () => reject(new Error('failed')), { once: true })
    w.postMessage({ type: 'run', id, req })
  })
  return { result, stop: () => w.postMessage({ type: 'stop', id }) }
}
