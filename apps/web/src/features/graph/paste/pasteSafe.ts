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
  /** Se omitieron los detectores de paquetes instalados (tardaron demasiado o no hubo worker). */
  degraded: boolean
}

/**
 * Como `parsePaste`, pero sin colgar la interfaz. Solo el núcleo: en el hilo principal. Con algún
 * detector de paquete: en un worker con presupuesto; si se pasa o falla, se termina y se repite
 * aquí con los detectores del núcleo. Nunca se evalúa una expresión de paquete en el hilo principal.
 */
export async function parsePasteSafe(text: string, detectors: readonly Detector[], hasPhrase: boolean): Promise<SafeParse> {
  if (!hasUntrusted(detectors)) return { result: parsePaste(text, detectors, hasPhrase), degraded: false }
  const { runner, budgetMs } = pasteConfig
  let job: PasteJob | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    job = runner({ text, detectors: toSpecs(detectors), hasPhrase })
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error('budget')), budgetMs)
    })
    return { result: await Promise.race([job.promise, timeout]), degraded: false }
  } catch {
    job?.cancel()
    return { result: parsePaste(text, trustedOnly(detectors), hasPhrase), degraded: true }
  } finally {
    clearTimeout(timer)
  }
}
