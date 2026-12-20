/// <reference lib="webworker" />
/**
 * Worker del pegado: evalúa los `regex_detect` de paquetes instalados fuera del hilo de la interfaz
 * (CWE-1333). Si una expresión hostil retrocede sin fin, quien lo lanzó lo termina con `terminate()`.
 * Entrada `{ text, detectors, hasPhrase }`; salida el `ParseResult`.
 */
import { compileDetectors, parsePaste } from './detect'
import type { PasteRequest } from './pasteSafe'

declare const self: DedicatedWorkerGlobalScope

self.addEventListener('message', (ev: MessageEvent<PasteRequest>) => {
  const { text, detectors, hasPhrase } = ev.data
  self.postMessage(parsePaste(text, compileDetectors(detectors), hasPhrase))
})
