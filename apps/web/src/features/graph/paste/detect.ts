import { ENTITY_TYPE_IDS, type EntityType } from '@/lib/catalog.generated'
import { MAX_VALUE } from '../sync/optimistic'

/** Tipo que recibe lo que no casa con ningún `regex_detect` (decisión B4: frases, no descarte). */
export const FALLBACK_TYPE = 'rastro.Phrase'
/** Tope por pegado: la cuota de un grafo es de 100.000 entidades (docs/api/F1.md §2). */
export const MAX_PASTE = 100_000

export interface Detector {
  typeId: string
  priority: number
  /** Texto de la expresión: es lo que viaja al Web Worker (un `RegExp` no se clona). */
  source: string
  /**
   * `true` si el tipo viene del paquete `core` (su regex es nuestra y se probó): corre en el hilo
   * principal. Un tipo de un paquete instalado no es de fiar (CWE-1333) y solo corre en el worker.
   */
  trusted: boolean
  re: RegExp
}

/** Lo que cruza al worker: sin el `RegExp` ni el indicador de confianza. */
export type DetectorSpec = Pick<Detector, 'typeId' | 'priority' | 'source'>

// Un paquete instalado solo puede declarar tipos con su propio prefijo (`type_namespace` en la API)
// y el id del núcleo ya existe (`package_exists`): estar en el catálogo estático basta para fiarse.
const CORE_IDS: ReadonlySet<string> = new Set(ENTITY_TYPE_IDS)

export interface Parsed {
  value: string
  typeId: string
}

export interface ParseResult {
  items: Parsed[]
  /** Trozos que no casaron con ningún tipo y no se pudieron guardar como frase. */
  ignored: number
  /** Valores repetidos en el mismo pegado (se funden en uno). */
  duplicates: number
}

/**
 * Detectores del catálogo, de mayor a menor `detect_priority` (SYSTEM_DESIGN §2.4: una URL, 90,
 * va antes que un email, 88, y que un dominio, 30). A igualdad, por id, para que sea determinista.
 * Una expresión inválida se salta: un tipo mal definido no debe romper el pegado.
 */
export function buildDetectors(types: readonly EntityType[]): Detector[] {
  const out: Detector[] = []
  for (const t of types) {
    if (!t.regex_detect) continue
    try {
      out.push({
        typeId: t.id, priority: t.detect_priority, source: t.regex_detect, trusted: CORE_IDS.has(t.id), re: new RegExp(t.regex_detect),
      })
    } catch {
      /* regex inválida en el catálogo */
    }
  }
  return out.sort((a, b) => b.priority - a.priority || a.typeId.localeCompare(b.typeId))
}

/** Detectores de fiar (los del núcleo): los únicos que pueden correr en el hilo principal. */
export const trustedOnly = (ds: readonly Detector[]): Detector[] => ds.filter((d) => d.trusted)
export const hasUntrusted = (ds: readonly Detector[]): boolean => ds.some((d) => !d.trusted)
export const toSpecs = (ds: readonly Detector[]): DetectorSpec[] => ds.map(({ typeId, priority, source }) => ({ typeId, priority, source }))

/** Recompone detectores (ya ordenados) a partir de sus especificaciones; salta las inválidas. */
export function compileDetectors(specs: readonly DetectorSpec[], trusted = false): Detector[] {
  const out: Detector[] = []
  for (const sp of specs) {
    try {
      out.push({ ...sp, trusted, re: new RegExp(sp.source) })
    } catch {
      /* regex inválida */
    }
  }
  return out
}

export function detectType(token: string, detectors: readonly Detector[]): string | null {
  for (const d of detectors) if (d.re.test(token)) return d.typeId
  return null
}

const SPLIT = /[\s,;|]+/
const WRAP_START = /^[<("'[]+/
const WRAP_END = /[>)"'\].,;:]+$/

/**
 * Convierte texto pegado en entidades tipadas.
 *
 * Por cada línea: si entera casa con un tipo, es una entidad (así «+34 600 123 456» o «Calle Mayor
 * 1» no se rompen por los espacios). Si no, se parte en tokens por espacios, comas, `;` y `|`,
 * quitando comillas y corchetes: cada token que casa es una entidad y los que no casan se
 * descartan. Si ningún token casa, la línea entera es una frase (`rastro.Phrase`), o se descarta
 * si el catálogo no tiene ese tipo.
 */
export function parsePaste(text: string, detectors: readonly Detector[], hasPhrase: boolean): ParseResult {
  const items: Parsed[] = []
  const seen = new Set<string>()
  let ignored = 0
  let duplicates = 0
  const add = (value: string, typeId: string) => {
    const key = `${typeId}\u0000${value}`
    if (seen.has(key)) {
      duplicates++
      return
    }
    seen.add(key)
    items.push({ value, typeId })
  }
  for (const raw of text.split(/\r\n|\r|\n/)) {
    const line = raw.trim()
    if (!line) continue
    if (items.length >= MAX_PASTE) {
      ignored++
      continue
    }
    if (line.length > MAX_VALUE) {
      ignored++
      continue
    }
    const whole = detectType(line, detectors)
    if (whole) {
      add(line, whole)
      continue
    }
    const tokens = line.split(SPLIT).map((t) => t.replace(WRAP_START, '').replace(WRAP_END, '')).filter(Boolean)
    let hit = 0
    if (tokens.length > 1) {
      for (const tok of tokens) {
        const id = detectType(tok, detectors)
        if (id) {
          add(tok, id)
          hit++
        } else ignored++
      }
    }
    if (hit) continue
    // ningún token casó: se deshace la cuenta de descartes y la línea es una frase
    if (tokens.length > 1) ignored -= tokens.length
    if (hasPhrase) add(line, FALLBACK_TYPE)
    else ignored++
  }
  return { items, ignored, duplicates }
}

/** Separación mínima entre nodos pegados, en píxeles de grafo: menos y las etiquetas se pisan. */
export const MIN_SPACING = 120
const MAX_SPACING = 280
/** ≈ ancho de un carácter de la etiqueta (12 px) y holgura del nodo. */
export const CHAR_PX = 6.6
const NODE_PAD = 44

/** Separación de la rejilla: al menos `MIN_SPACING`, y más si hay etiquetas largas (con tope). */
export function spacingFor(values: readonly string[]): number {
  let longest = 0
  for (const v of values) if (v.length > longest) longest = v.length
  return Math.min(MAX_SPACING, Math.max(MIN_SPACING, Math.ceil(longest * CHAR_PX + NODE_PAD)))
}

/** Posiciones en rejilla, de lado ≈ √n, centrada en (cx, cy). */
export function gridPositions(n: number, cx: number, cy: number, spacing = MIN_SPACING): { x: number; y: number }[] {
  const cols = Math.max(1, Math.ceil(Math.sqrt(n)))
  const rows = Math.ceil(n / cols)
  const x0 = cx - ((cols - 1) * spacing) / 2
  const y0 = cy - ((rows - 1) * spacing) / 2
  return Array.from({ length: n }, (_, i) => ({ x: x0 + (i % cols) * spacing, y: y0 + Math.floor(i / cols) * spacing }))
}

