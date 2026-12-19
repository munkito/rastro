import type { GraphSigma } from './sigmaConfig'

let active: GraphSigma | null = null

/** El sigma del lienzo abierto, para quien necesita leer lo que dibuja (la imagen de F4b) sin tocarlo. */
export const getActiveSigma = (): GraphSigma | null => active
export function setActiveSigma(s: GraphSigma | null): void {
  active = s
}
