/**
 * Cron de 5 campos para las programaciones (F5-PLAN §1.7, F5-18): el mismo subconjunto que el analizador del
 * servidor (`rastro_sdk/machines/cron.py`). `minuto hora día-del-mes mes día-de-la-semana`:
 * - el minuto es **un solo número** (0-59), así que el intervalo mínimo es de 1 h;
 * - los demás admiten `*`, número, lista (`1,15`), rango (`1-5`) y paso (`1-23/6`, `1-5/2`);
 * - día de la semana 0-7 (0 y 7, domingo), sin nombres;
 * - si se restringen el día del mes y el de la semana, vale cualquiera de los dos.
 *
 * `nextFires` calcula las próximas ejecuciones en la zona IANA elegida. Con el cambio de hora, una hora que no
 * existe se salta y una repetida se ejecuta una sola vez (la primera pasada). Es solo una vista previa: manda el
 * servidor (`next_runs` de la programación).
 */

export type CronErrorCode = 'cron_fields' | 'cron_minute' | 'cron_range' | 'cron_syntax' | 'cron_never' | 'cron_timezone'
export type CronFieldName = 'minute' | 'hour' | 'dom' | 'month' | 'dow'

export class CronError extends Error {
  readonly code: CronErrorCode
  readonly field: CronFieldName | null
  constructor(code: CronErrorCode, field: CronFieldName | null = null) {
    super(code)
    this.code = code
    this.field = field
  }
}

export interface CronSpec {
  text: string
  minute: number
  /** Horas ordenadas. */
  hours: number[]
  days: Set<number>
  months: Set<number>
  /** 0 = domingo. */
  weekdays: Set<number>
  daysAny: boolean
  weekdaysAny: boolean
}

export const MAX_CRON_CHARS = 100
const SEARCH_DAYS = 366 * 9
const DAY = 86_400_000
const DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
const FIELDS: [CronFieldName, number, number][] = [
  ['hour', 0, 23],
  ['dom', 1, 31],
  ['month', 1, 12],
  ['dow', 0, 7],
]

function num(raw: string, field: CronFieldName, lo: number, hi: number): number {
  if (!/^[0-9]{1,2}$/.test(raw)) throw new CronError('cron_syntax', field)
  const v = Number(raw)
  if (v < lo || v > hi) throw new CronError('cron_range', field)
  return v
}

function part(raw: string, field: CronFieldName, lo: number, hi: number): number[] {
  const slash = raw.indexOf('/')
  const base = slash < 0 ? raw : raw.slice(0, slash)
  let start: number
  let end: number
  if (base === '*') [start, end] = [lo, hi]
  else if (base.includes('-')) {
    const [a = '', b = '', ...extra] = base.split('-')
    if (extra.length) throw new CronError('cron_syntax', field)
    start = num(a, field, lo, hi)
    end = num(b, field, lo, hi)
    if (start > end) throw new CronError('cron_range', field)
  } else if (slash >= 0) throw new CronError('cron_syntax', field)
  else start = end = num(base, field, lo, hi)
  let step = 1
  if (slash >= 0) {
    step = num(raw.slice(slash + 1), field, 0, 99)
    if (step < 1 || step > Math.max(end - start, 1)) throw new CronError('cron_range', field)
  }
  const out: number[] = []
  for (let v = start; v <= end; v += step) out.push(v)
  return out
}

function field(raw: string, name: CronFieldName, lo: number, hi: number): Set<number> {
  const out = new Set<number>()
  for (const p of raw.split(',')) {
    if (!p) throw new CronError('cron_syntax', name)
    for (const v of part(p, name, lo, hi)) out.add(v)
  }
  return out
}

/** Analiza la expresión. Lanza `CronError` (con el campo que falla) si no vale. */
export function parseCron(expr: string): CronSpec {
  if (typeof expr !== 'string' || expr.length > MAX_CRON_CHARS) throw new CronError('cron_syntax')
  const raw = expr.trim().split(/\s+/)
  if (raw.length !== 5) throw new CronError('cron_fields')
  const [m = '', ...rest] = raw
  if (/[*,\-/]/.test(m)) throw new CronError('cron_minute', 'minute')
  const minute = num(m, 'minute', 0, 59)
  const [hours, days, months, wd] = rest.map((r, i) => field(r, FIELDS[i]![0], FIELDS[i]![1], FIELDS[i]![2])) as [Set<number>, Set<number>, Set<number>, Set<number>]
  const spec: CronSpec = {
    text: raw.join(' '),
    minute,
    hours: [...hours].sort((a, b) => a - b),
    days,
    months,
    weekdays: new Set([...wd].map((d) => d % 7)),
    daysAny: rest[1] === '*',
    weekdaysAny: rest[3] === '*',
  }
  if (spec.weekdaysAny && ![...spec.months].some((mo) => [...spec.days].some((d) => d <= DAYS_IN_MONTH[mo - 1]!))) {
    throw new CronError('cron_never', 'dom')
  }
  return spec
}

/** Devuelve el error de una expresión o `null` si es válida. */
export function cronProblem(expr: string): CronError | null {
  try {
    parseCron(expr)
    return null
  } catch (e) {
    if (e instanceof CronError) return e
    throw e
  }
}

const formatters = new Map<string, Intl.DateTimeFormat>()
function zoneFormat(tz: string): Intl.DateTimeFormat {
  let f = formatters.get(tz)
  if (!f) {
    f = new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' })
    formatters.set(tz, f)
  }
  return f
}

export function isValidTimeZone(tz: string): boolean {
  try {
    zoneFormat(tz)
    return true
  } catch {
    return false
  }
}

/** Zona horaria del navegador (la de las programaciones nuevas por defecto). */
export function browserTimeZone(): string {
  try {
    const tz = new Intl.DateTimeFormat().resolvedOptions().timeZone
    return tz && isValidTimeZone(tz) ? tz : 'UTC'
  } catch {
    return 'UTC'
  }
}

function localParts(ms: number, tz: string): { y: number; mo: number; d: number; h: number; mi: number; s: number } {
  const p: Record<string, number> = {}
  for (const x of zoneFormat(tz).formatToParts(new Date(ms))) if (x.type !== 'literal') p[x.type] = Number(x.value)
  return { y: p.year!, mo: p.month!, d: p.day!, h: p.hour! % 24, mi: p.minute!, s: p.second! }
}

/** Desfase de la zona respecto a UTC (ms) en el instante dado. */
function offsetAt(ms: number, tz: string): number {
  const p = localParts(ms, tz)
  return Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) - Math.floor(ms / 1000) * 1000
}

/** Instante UTC de una hora local: `null` si no existe (salto de primavera); la primera pasada si se repite. */
function localToUtc(y: number, mo: number, d: number, h: number, mi: number, tz: string): number | null {
  const local = Date.UTC(y, mo - 1, d, h, mi)
  const offsets = new Set([offsetAt(local - DAY, tz), offsetAt(local + DAY, tz)])
  const valid = [...offsets].map((o) => local - o).filter((c) => offsetAt(c, tz) === local - c)
  return valid.length ? Math.min(...valid) : null
}

function dayMatches(spec: CronSpec, y: number, mo: number, d: number): boolean {
  if (!spec.months.has(mo)) return false
  const dom = spec.days.has(d)
  const dow = spec.weekdays.has(new Date(Date.UTC(y, mo - 1, d)).getUTCDay())
  return spec.daysAny || spec.weekdaysAny ? dom && dow : dom || dow
}

/** La primera ejecución estrictamente posterior a `after`, o `null` si la programación no se ejecuta nunca. */
export function nextFire(spec: CronSpec, after: Date, tz: string): Date | null {
  if (!isValidTimeZone(tz)) throw new CronError('cron_timezone')
  const p = localParts(after.getTime(), tz)
  const start = Date.UTC(p.y, p.mo - 1, p.d) - DAY
  for (let n = 0; n < SEARCH_DAYS; n++) {
    const day = new Date(start + n * DAY)
    const [y, mo, d] = [day.getUTCFullYear(), day.getUTCMonth() + 1, day.getUTCDate()]
    if (!dayMatches(spec, y, mo, d)) continue
    for (const h of spec.hours) {
      const ms = localToUtc(y, mo, d, h, spec.minute, tz)
      if (ms !== null && ms > after.getTime()) return new Date(ms)
    }
  }
  return null
}

/** Las próximas `count` ejecuciones de `expr` en `tz`, a partir de `after`. Lanza `CronError` si no es válida. */
export function nextFires(expr: string, tz: string, after: Date = new Date(), count = 3): Date[] {
  const spec = parseCron(expr)
  const out: Date[] = []
  let cur = after
  for (let i = 0; i < count; i++) {
    const f = nextFire(spec, cur, tz)
    if (!f) break
    out.push(f)
    cur = f
  }
  return out
}
