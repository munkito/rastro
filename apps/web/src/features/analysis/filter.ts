/**
 * Filtros y búsqueda dentro del grafo (F3a-05, F3a-06). Funciones puras; la interfaz decide si el
 * resultado se resalta, se selecciona o se oculta el resto (docs/F3a-PLAN.md §1.2).
 */
export interface FilterEntity {
  id: string
  type_id: string
  value: string
  properties: Record<string, unknown>
  bookmark: string | null
  weight: number
  provenance?: unknown[]
}

export type PropOp = 'eq' | 'ne' | 'contains' | 'regex' | 'gt' | 'lt' | 'between'
export type Cond =
  | { kind: 'type'; types: string[] }
  | { kind: 'prop'; name: string; op: PropOp; value: string; value2?: string }
  | { kind: 'bookmark'; colors: (string | null)[] }
  | { kind: 'weight'; min?: number; max?: number }
  | { kind: 'transform'; ids: string[] }
  | { kind: 'provDate'; from?: string; to?: string }
export interface Filter {
  mode: 'and' | 'or'
  conds: Cond[]
}
export type FilterError = { index: number; code: 'regex_invalid' | 'regex_long' | 'number_invalid' | 'date_invalid' | 'cond_invalid' }
export type Compiled = { ok: true; test: (e: FilterEntity) => boolean } | { ok: false; error: FilterError }

export const MAX_REGEX = 200
/** Una regex solo mira el principio de cada texto: acota el coste de un patrón malo. */
export const REGEX_SCAN = 2048
const DAY = 86_400_000

/** Minúsculas y sin diacríticos («Señal» → «senal»). */
export const norm = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/** Textos comparables de un valor: los primitivos; las listas, cada elemento; los objetos, nada. */
function texts(v: unknown): string[] {
  if (v === null || v === undefined) return []
  if (Array.isArray(v)) return v.flatMap((x) => (typeof x === 'object' ? [] : texts(x)))
  if (typeof v === 'string') return [v]
  if (typeof v === 'number' || typeof v === 'boolean') return [String(v)]
  return []
}
const propOf = (e: FilterEntity, name: string): unknown => (name === 'value' ? e.value : Object.hasOwn(e.properties, name) ? e.properties[name] : undefined)

/** «2020-05-01» → inicio de ese día en UTC; null si no es una fecha válida. */
function day(s: string | undefined): number | null {
  if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null
  const t = Date.parse(`${s}T00:00:00Z`)
  return Number.isNaN(t) || new Date(t).toISOString().slice(0, 10) !== s ? null : t
}
const num = (s: string) => (s.trim() !== '' && Number.isFinite(Number(s)) ? Number(s) : null)

function compileProp(c: Extract<Cond, { kind: 'prop' }>, index: number): Compiled {
  const get = (e: FilterEntity) => texts(propOf(e, c.name))
  switch (c.op) {
    case 'eq':
    case 'ne': {
      const want = norm(c.value.trim())
      const eq = (e: FilterEntity) => get(e).some((t) => norm(t.trim()) === want)
      return { ok: true, test: c.op === 'eq' ? eq : (e) => !eq(e) }
    }
    case 'contains': {
      const want = norm(c.value)
      return { ok: true, test: (e) => get(e).some((t) => norm(t).includes(want)) }
    }
    case 'regex': {
      if (c.value.length > MAX_REGEX) return { ok: false, error: { index, code: 'regex_long' } }
      let re: RegExp
      try {
        re = new RegExp(c.value, 'iu')
      } catch {
        return { ok: false, error: { index, code: 'regex_invalid' } }
      }
      return { ok: true, test: (e) => get(e).some((t) => re.test(t.slice(0, REGEX_SCAN))) }
    }
    case 'gt':
    case 'lt': {
      const n = num(c.value)
      if (n === null) return { ok: false, error: { index, code: 'number_invalid' } }
      const cmp = c.op === 'gt' ? (x: number) => x > n : (x: number) => x < n
      return {
        ok: true,
        test: (e) =>
          get(e).some((t) => {
            const x = num(t)
            return x !== null && cmp(x)
          }),
      }
    }
    case 'between': {
      const a = day(c.value)
      const b = day(c.value2)
      if (a === null || b === null) return { ok: false, error: { index, code: 'date_invalid' } }
      // límites al revés («del 31 al 1»): se entiende el mismo intervalo
      const from = Math.min(a, b)
      const to = Math.max(a, b)
      return {
        ok: true,
        test: (e) =>
          get(e).some((t) => {
            const x = Date.parse(t)
            return !Number.isNaN(x) && x >= from && x < to + DAY
          }),
      }
    }
  }
}

const provItems = (e: FilterEntity) =>
  (Array.isArray(e.provenance) ? e.provenance : []).filter((p): p is Record<string, unknown> => !!p && typeof p === 'object')

function compileCond(c: Cond, index: number): Compiled {
  switch (c.kind) {
    case 'type': {
      const set = new Set(c.types)
      return { ok: true, test: (e) => set.has(e.type_id) }
    }
    case 'prop':
      return compileProp(c, index)
    case 'bookmark': {
      const set = new Set(c.colors)
      return { ok: true, test: (e) => set.has(e.bookmark ?? null) }
    }
    case 'weight':
      if ([c.min, c.max].some((x) => x !== undefined && !Number.isFinite(x))) return { ok: false, error: { index, code: 'number_invalid' } }
      return { ok: true, test: (e) => (c.min === undefined || e.weight >= c.min) && (c.max === undefined || e.weight <= c.max) }
    case 'transform': {
      const set = new Set(c.ids)
      return { ok: true, test: (e) => provItems(e).some((p) => typeof p.transform_id === 'string' && set.has(p.transform_id)) }
    }
    case 'provDate': {
      const d1 = c.from ? day(c.from) : -Infinity
      const d2 = c.to ? day(c.to) : Infinity
      if (d1 === null || d2 === null) return { ok: false, error: { index, code: 'date_invalid' } }
      const from = Math.min(d1, d2)
      const to = Math.max(d1, d2)
      return {
        ok: true,
        test: (e) =>
          provItems(e).some((p) => {
            const x = typeof p.executed_at === 'string' ? Date.parse(p.executed_at) : NaN
            return !Number.isNaN(x) && x >= from && x < to + DAY
          }),
      }
    }
    default:
      // datos que no salen del diálogo (una vista guardada a mano, por ejemplo)
      return { ok: false, error: { index, code: 'cond_invalid' } }
  }
}

export function compileFilter(f: Filter): Compiled {
  const tests: ((e: FilterEntity) => boolean)[] = []
  for (const [i, c] of f.conds.entries()) {
    const r = compileCond(c, i)
    if (!r.ok) return r
    tests.push(r.test)
  }
  if (!tests.length) return { ok: true, test: () => true }
  return { ok: true, test: f.mode === 'or' ? (e) => tests.some((t) => t(e)) : (e) => tests.every((t) => t(e)) }
}

export function matchIds(entities: Iterable<FilterEntity>, test: (e: FilterEntity) => boolean): string[] {
  const out: string[] = []
  for (const e of entities) if (test(e)) out.push(e.id)
  return out
}

/** Busca en valor y propiedades; primero las que casan en el valor. */
export function searchGraph(entities: Iterable<FilterEntity>, query: string): string[] {
  const q = norm(query.trim()).slice(0, MAX_REGEX)
  if (!q) return []
  const first: string[] = []
  const then: string[] = []
  for (const e of entities) {
    if (norm(e.value).includes(q)) first.push(e.id)
    else if (Object.values(e.properties).some((v) => texts(v).some((t) => norm(t).includes(q)))) then.push(e.id)
  }
  return [...first, ...then]
}
