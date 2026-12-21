/** El cron en llano («Cada lunes a las 07:00»), sin jerga, en el idioma de la interfaz (DESIGN_SYSTEM §17.2). */
import type { TFunction } from 'i18next'
import type { CronSpec } from './cron'

const pad = (n: number) => String(n).padStart(2, '0')
const list = (locale: string, items: string[]) => new Intl.ListFormat(locale, { style: 'long', type: 'conjunction' }).format(items)
// 5/1/2023 fue jueves; sirve de ancla para sacar los nombres de los días de la semana
const weekday = (locale: string, d: number) => new Intl.DateTimeFormat(locale, { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2023, 0, 1 + d)))
const month = (locale: string, m: number) => new Intl.DateTimeFormat(locale, { month: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2023, m - 1, 1)))
const sameSet = (s: Set<number>, vals: number[]) => s.size === vals.length && vals.every((v) => s.has(v))
const sorted = (s: Set<number>) => [...s].sort((a, b) => a - b)

function dayPart(t: TFunction, spec: CronSpec, locale: string): string {
  const wd = sorted(spec.weekdays)
  const days = sorted(spec.days)
  const weekdays = () =>
    sameSet(spec.weekdays, [1, 2, 3, 4, 5])
      ? t('automation.cron.d_workdays')
      : wd.length === 1
        ? t('automation.cron.d_weekly', { day: weekday(locale, wd[0]!) })
        : t('automation.cron.d_weekdays', { days: list(locale, wd.map((d) => weekday(locale, d))) })
  const monthDays = () => t('automation.cron.d_monthdays', { count: days.length, days: list(locale, days.map(String)) })
  if (spec.daysAny && spec.weekdaysAny) return t('automation.cron.d_daily')
  if (spec.daysAny) return weekdays()
  if (spec.weekdaysAny) return monthDays()
  return t('automation.cron.d_either', { a: monthDays(), b: weekdays().toLowerCase() })
}

function timePart(t: TFunction, spec: CronSpec, locale: string): { text: string; hourly: boolean } {
  if (spec.hours.length === 24) {
    return { text: spec.minute === 0 ? t('automation.cron.t_hourly_sharp') : t('automation.cron.t_hourly', { minute: spec.minute }), hourly: true }
  }
  if (spec.hours.length > 6) return { text: t('automation.cron.t_many', { count: spec.hours.length, minute: spec.minute }), hourly: false }
  return { text: t('automation.cron.t_at', { times: list(locale, spec.hours.map((h) => `${pad(h)}:${pad(spec.minute)}`)) }), hourly: false }
}

/** Frase en llano para una expresión ya analizada. */
export function describeCron(t: TFunction, spec: CronSpec, locale: string): string {
  const time = timePart(t, spec, locale)
  const months = spec.months.size === 12 ? '' : t('automation.cron.only_months', { months: list(locale, sorted(spec.months).map((m) => month(locale, m))) })
  // «Cada hora…» ya dice el ritmo: no hace falta «Cada día» delante
  const head = time.hourly && spec.daysAny && spec.weekdaysAny ? time.text : `${dayPart(t, spec, locale)}${time.hourly ? ', ' : ' '}${time.text}`
  const out = `${head}${months}`
  return out.charAt(0).toUpperCase() + out.slice(1)
}
