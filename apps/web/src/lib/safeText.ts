/**
 * Texto que escribe un agente (valores de entidad, ajustes, motivo, nombres) listo para enseñarlo a una persona que
 * va a aprobar algo (docs/DESIGN_SYSTEM.md §18). Los caracteres de control, de formato (bidi, ancho cero, soft hyphen…)
 * y los separadores de línea se sustituyen por un escape visible `<U+202E>`; `hidden` avisa de que había alguno.
 */
export interface SafeText {
  text: string
  hidden: boolean
}

// Cc (C0, DEL, C1), Cf (bidi, ancho cero, U+00AD, U+FEFF, etiquetas…) y los separadores de línea y de párrafo.
const RISKY = /[\p{Cc}\p{Cf}\u2028\u2029]/u

export function safeText(value: unknown, opts: { multiline?: boolean } = {}): SafeText {
  if (value == null) return { text: '', hidden: false }
  const s = typeof value === 'string' ? value : String(value)
  let hidden = false
  let text = ''
  for (const ch of s) {
    if (!RISKY.test(ch) || (opts.multiline && (ch === '\n' || ch === '\t'))) {
      text += ch
      continue
    }
    hidden = true
    text += `<U+${(ch.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, '0')}>`
  }
  return { text, hidden }
}
