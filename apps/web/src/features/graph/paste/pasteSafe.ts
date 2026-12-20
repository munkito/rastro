import { hasUntrusted, parsePaste, toSpecs, trustedOnly } from './detect'
import type { Detector, DetectorSpec, ParseResult } from './detect'

/** Tiempo máximo para detectar con expresiones de paquetes instalados (CWE-1333). */
export const PASTE_BUDGET_MS = 2000

export interface PasteRequest {
  text: string
  detectors: DetectorSpec[]
  hasPhrase: boolean
}

/** Un análisis en marcha: `cancel` lo corta de verdad (en el worker, `terminate()`). */
export interface PasteJob {
  promise: Promise<ParseResult>
  cancel(): void
}
export type PasteRunner = (req: PasteRequest) => PasteJob

/** Lanza un worker de módulo por análisis y lo termina al acabar o al cancelar. */
export const workerRunner: PasteRunner = (req) => {
  if (typeof Worker === 'undefined') return { promise: Promise.reject(new Error('no_worker')), cancel: () => {} }
  const w = new Worker(new URL('./pasteWorker.ts', import.meta.url), { type: 'module' })
  const promise = new Promise<ParseResult>((resolve, reject) => {
    w.addEventListener('message', (ev: MessageEvent<ParseResult>) => resolve(ev.data), { once: true })
    w.addEventListener('error', () => reject(new Error('worker_failed')), { once: true })
    w.postMessage(req)
  }).finally(() => w.terminate())
  return { promise, cancel: () => w.terminate() }
}

/** Ajustes sustituibles: las pruebas inyectan un ejecutor falso (jsdom no tiene `Worker`). */
export const pasteConfig: { runner: PasteRunner; budgetMs: number } = { runner: workerRunner, budgetMs: PASTE_BUDGET_MS }

export interface SafeParse {
  result: ParseResult
  /** Se omitieron los detectores de paquetes instalados (tardaron demasiado, fallaron o no hubo worker). */
  degraded: boolean
}

// Identidades de `detectors` (las que fija `buildDetectors` en `open`) que ya agotaron el presupuesto:
// las siguientes vistas previas y pegados no esperan otros 2 s para llegar a lo mismo.
const overBudget = new WeakSet<readonly Detector[]>()
export const isOverBudget = (detectors: readonly Detector[]): boolean => overBudget.has(detectors)

/**
 * Como `parsePaste`, pero sin colgar la interfaz. Solo el núcleo: en el hilo principal. Con algún
 * detector de paquete: en un worker con presupuesto; si se pasa o falla, se termina y se repite
 * aquí con los detectores del núcleo. Nunca se evalúa una expresión de paquete en el hilo principal.
 * Con `signal` abortado se cancela el trabajo y la promesa se rechaza con `AbortError`.
 */
export async function parsePasteSafe(
  text: string, detectors: readonly Detector[], hasPhrase: boolean, signal?: AbortSignal,
): Promise<SafeParse> {
  if (!hasUntrusted(detectors)) return { result: parsePaste(text, detectors, hasPhrase), degraded: false }
  const degrade = (): SafeParse => ({ result: parsePaste(text, trustedOnly(detectors), hasPhrase), degraded: true })
  if (overBudget.has(detectors)) return degrade()
  if (signal?.aborted) throw new DOMException('aborted', 'AbortError')
  const { runner, budgetMs } = pasteConfig
  let job: PasteJob | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let onAbort: (() => void) | undefined
  try {
    job = runner({ text, detectors: toSpecs(detectors), hasPhrase })
    const stop = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error('budget')), budgetMs)
      onAbort = () => reject(new DOMException('aborted', 'AbortError'))
      signal?.addEventListener('abort', onAbort, { once: true })
    })
    return { result: await Promise.race([job.promise, stop]), degraded: false }
  } catch (err) {
    job?.cancel()
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    if (err instanceof Error && err.message === 'budget') overBudget.add(detectors)
    return degrade()
  } finally {
    clearTimeout(timer)
    if (onAbort) signal?.removeEventListener('abort', onAbort)
  }
}
