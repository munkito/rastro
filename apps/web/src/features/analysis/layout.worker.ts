/// <reference lib="webworker" />
/**
 * Worker de layouts (F3a-07): calcula fuera del hilo de la interfaz. Mensajes:
 * entrada `{ type: 'run', id, req }` o `{ type: 'stop', id }`; salida `progress`, `done` o `error`.
 */
import { computeLayout, LayoutError, type LayoutRequest } from './layoutCompute'

declare const self: DedicatedWorkerGlobalScope
const stopped = new Set<number>()
// deja pasar los mensajes («Parar») entre paso y paso de ForceAtlas2
const tick = () => new Promise<void>((r) => setTimeout(r, 0))

/**
 * Con `addEventListener`, no con `onmessage`: elkjs (`elk.bundled.js`), al cargarse dentro de un
 * worker, se instala como `self.onmessage` y contestaría a nuestros mensajes. Tras cada cálculo se
 * quita lo que haya puesto (ver `release`).
 */
self.addEventListener('message', async (ev: MessageEvent<{ type: 'run'; id: number; req: LayoutRequest } | { type: 'stop'; id: number }>) => {
  const m = ev.data
  if (m.type === 'stop') {
    stopped.add(m.id)
    return
  }
  try {
    const pos = await computeLayout(m.req, async (done) => {
      self.postMessage({ type: 'progress', id: m.id, done })
      await tick()
      return !stopped.has(m.id)
    })
    self.postMessage({ type: 'done', id: m.id, positions: [...pos].map(([id, p]) => [id, p.x, p.y]) })
  } catch (e) {
    self.postMessage({ type: 'error', id: m.id, code: e instanceof LayoutError ? e.code : 'failed' })
  } finally {
    stopped.delete(m.id)
    release()
  }
})

/** Quita el `onmessage` que deja elkjs al cargarse, para que solo responda este worker. */
function release() {
  self.onmessage = null
}
release()
