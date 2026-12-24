/**
 * Comprobación en el cliente del subconjunto seguro de `neighbors.match` (ADR 0018). El verificador del SDK y la API ya
 * rechazan lo demás; esto es una segunda barrera para que una expresión con retroceso exponencial nunca llegue a
 * ejecutarse en el navegador: grupos repetidos que contienen otra repetición o una alternativa (`(a+)+`, `(a|aa)+`),
 * referencias hacia atrás, aserciones, banderas en línea, `[]` y `[^]`, más de 8 alternativas y más de 3 repeticiones
 * de longitud variable.
 */
const MAX_LEN = 200
const MAX_VARIABLE = 3
/** Alternativas (`|`) en toda la expresión: una cadena de grupos `(.|..)(.|..)…` crece como 2^n. */
const MAX_ALTERNATIVES = 8

export interface SafeLimits {
  maxLen?: number
  maxVariable?: number
}

export function isSafePattern(src: string, { maxLen = MAX_LEN, maxVariable = MAX_VARIABLE }: SafeLimits = {}): boolean {
  if (src.length > maxLen) return false
  if (/\\[1-9k]|\(\?[^:]/.test(src)) return false // \1, \k<n>, (?=, (?!, (?<, (?P, (?i…
  // `[]` y `[^]` son clases completas en JavaScript (sin la bandera u) y el principio de una clase en Python y RE2:
  // las dos lecturas no coinciden, así que no se admiten (hallazgo F1 de la pasada dirigida). Se mira en el recorrido,
  // que ya sabe qué barra escapa a qué: una expresión regular sobre el texto se dejaba engañar por `\\[]`.
  let alternatives = 0
  const stack: { inner: boolean }[] = []
  let variable = 0
  let lastGroupInner: boolean | null = null // el grupo que acaba de cerrarse, si lo hay
  for (let i = 0; i < src.length; i++) {
    const c = src[i]!
    if (c === '\\') {
      i++
      lastGroupInner = null
      continue
    }
    if (c === '[') {
      // salta la clase entera (los `\]` escapados incluidos)
      i++
      if (src[i] === '^') i++
      if (src[i] === ']') return false
      while (i < src.length && src[i] !== ']') i += src[i] === '\\' ? 2 : 1
      lastGroupInner = null
      continue
    }
    if (c === '(') {
      stack.push({ inner: false })
      lastGroupInner = null
      continue
    }
    if (c === ')') {
      const g = stack.pop()
      if (!g) return false
      lastGroupInner = g.inner
      continue
    }
    const quant = c === '*' || c === '+' || c === '?' || c === '{'
    if (c === '|' && ++alternatives > MAX_ALTERNATIVES) return false
    if (c === '|' || quant) for (const g of stack) g.inner = true
    if (quant) {
      let variableHere = c !== '?'
      if (c === '{') {
        const m = /^\{(\d+)(,(\d*))?\}/.exec(src.slice(i))
        if (!m) return false
        variableHere = m[2] !== undefined && m[3] !== m[1]
        i += m[0].length - 1
      }
      // un grupo con repetición o alternativa dentro no se repite, ni siquiera un número fijo de veces (`(.|..){40}`)
      if (lastGroupInner) return false
      if (variableHere && ++variable > maxVariable) return false
      if (src[i + 1] === '?') i++ // perezoso
      lastGroupInner = null
      continue
    }
    lastGroupInner = null
  }
  return stack.length === 0
}
