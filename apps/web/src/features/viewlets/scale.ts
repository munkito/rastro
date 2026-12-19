/**
 * De valores a aspecto (F3b-B4, decisión 2 del plan): tamaño de 0,6× a 2,5× el normal y color de una rampa de
 * un solo tono; para comunidades, la paleta categórica de DESIGN_SYSTEM §2.3 (las 8 mayores) y gris el resto.
 * Funciones puras.
 */

export const SIZE_MIN = 0.6
export const SIZE_MAX = 2.5
/** Rampa secuencial de un tono (azul, de claro a oscuro): legible sobre el lienzo claro y el oscuro. */
/**
 * Rampas de intensidad, una por tema: el valor alto es siempre el de más contraste con el lienzo, y ningún
 * escalón baja de 3:1 contra él (claro: blanco; oscuro: casi negro). DESIGN_SYSTEM §15.
 */
export const RAMPS = {
  light: ['#3b82f6', '#2563eb', '#1d4ed8', '#1e40af', '#1e3a8a'],
  dark: ['#3b82f6', '#60a5fa', '#93c5fd', '#bfdbfe', '#dbeafe'],
} as const
export type Theme = keyof typeof RAMPS
/** Paleta categórica apta para daltonismo (Okabe-Ito, sin el negro), distinta de los colores de categoría. */
export const CATEGORICAL = ['#0072b2', '#e69f00', '#009e73', '#cc79a7', '#56b4e9', '#d55e00', '#f0e442'] as const
export const OTHER_COLOR = '#9ca3af'

export type Scale = 'linear' | 'log'
export interface Style {
  /** Multiplica el tamaño normal del nodo. */
  factor: number
  color: string
}
export type Legend =
  | { kind: 'empty' }
  | { kind: 'range'; min: number; max: number; scale: Scale }
  | { kind: 'groups'; groups: { color: string; count: number; ids: string[] }[]; total: number; other: number }

const finite = (v: number) => Number.isFinite(v)
const tr = (v: number, scale: Scale) => (scale === 'log' ? Math.log10(1 + Math.max(0, v)) : v)

export function styleFor(
  values: ReadonlyMap<string, number>,
  opts: { scale: Scale; categorical: boolean; theme?: Theme },
): { styles: Map<string, Style>; legend: Legend } {
  const styles = new Map<string, Style>()
  const ok = [...values].filter(([, v]) => finite(v))
  if (!ok.length) return { styles, legend: { kind: 'empty' } }
  if (opts.categorical) return groups(ok)
  const RAMP = RAMPS[opts.theme ?? 'light']
  let lo = Infinity
  let hi = -Infinity
  for (const [, v] of ok) {
    const t = tr(v, opts.scale)
    lo = Math.min(lo, t)
    hi = Math.max(hi, t)
  }
  // a mitades: con ±1e308, hi - lo desbordaría a Infinity y el factor saldría NaN
  const span = hi / 2 - lo / 2
  for (const [id, v] of ok) {
    if (span === 0) {
      styles.set(id, { factor: 1, color: RAMP[Math.floor(RAMP.length / 2)]! })
      continue
    }
    const u = Math.min(1, Math.max(0, (tr(v, opts.scale) / 2 - lo / 2) / span))
    styles.set(id, { factor: SIZE_MIN + u * (SIZE_MAX - SIZE_MIN), color: RAMP[Math.round(u * (RAMP.length - 1))]! })
  }
  const raw = ok.map(([, v]) => v)
  return { styles, legend: { kind: 'range', min: Math.min(...raw), max: Math.max(...raw), scale: opts.scale } }
}

function groups(ok: [string, number][]): { styles: Map<string, Style>; legend: Legend } {
  const count = new Map<number, number>()
  for (const [, c] of ok) count.set(c, (count.get(c) ?? 0) + 1)
  // de mayor a menor; a igualdad, por número de comunidad (estable)
  const order = [...count].sort((a, b) => b[1] - a[1] || a[0] - b[0])
  const color = new Map(order.slice(0, CATEGORICAL.length).map(([c], i) => [c, CATEGORICAL[i]!]))
  const styles = new Map<string, Style>()
  for (const [id, c] of ok) styles.set(id, { factor: 1, color: color.get(c) ?? OTHER_COLOR })
  return {
    styles,
    legend: {
      kind: 'groups',
      groups: order
        .slice(0, CATEGORICAL.length)
        .map(([c, n]) => ({ color: color.get(c)!, count: n, ids: ok.filter(([, x]) => x === c).map(([id]) => id) })),
      total: order.length,
      other: Math.max(0, order.length - CATEGORICAL.length),
    },
  }
}
