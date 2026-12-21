import { describe, expect, it } from 'vitest'
import { browserTimeZone, CronError, cronProblem, isValidTimeZone, nextFires, parseCron } from './cron'

const iso = (ds: Date[]) => ds.map((d) => d.toISOString())
const MAD = 'Europe/Madrid'

describe('analizador de cron', () => {
  it('lee número, lista, rango y paso', () => {
    const s = parseCron('30 1-3,22 */10 1,6 1-5')
    expect(s.minute).toBe(30)
    expect(s.hours).toEqual([1, 2, 3, 22])
    expect([...s.days].slice(0, 4)).toEqual([1, 11, 21, 31])
    expect([...s.months]).toEqual([1, 6])
    expect([...s.weekdays]).toEqual([1, 2, 3, 4, 5])
    expect(parseCron('0 */6 * * *').hours).toEqual([0, 6, 12, 18])
    expect(parseCron('0 8-18/5 * * *').hours).toEqual([8, 13, 18])
  })

  it('el domingo es 0 y 7', () => {
    expect([...parseCron('0 7 * * 7').weekdays]).toEqual([0])
    expect([...parseCron('0 7 * * 0,7').weekdays]).toEqual([0])
  })

  it.each([
    ['0 7 * *', 'cron_fields', null],
    ['0 7 * * * *', 'cron_fields', null],
    ['* 7 * * *', 'cron_minute', 'minute'],
    ['*/5 7 * * *', 'cron_minute', 'minute'],
    ['1,2 7 * * *', 'cron_minute', 'minute'],
    ['1-5 7 * * *', 'cron_minute', 'minute'],
    ['60 7 * * *', 'cron_range', 'minute'],
    ['0 24 * * *', 'cron_range', 'hour'],
    ['0 7 0 * *', 'cron_range', 'dom'],
    ['0 7 * 13 *', 'cron_range', 'month'],
    ['0 7 * * 8', 'cron_range', 'dow'],
    ['0 7 * * MON', 'cron_syntax', 'dow'],
    ['0 7 5/2 * *', 'cron_syntax', 'dom'],
    ['0 7 1,,2 * *', 'cron_syntax', 'dom'],
    ['0 9-7 * * *', 'cron_range', 'hour'],
    ['0 */0 * * *', 'cron_range', 'hour'],
    ['0 */99 * * *', 'cron_range', 'hour'],
    ['0 1-2-3 * * *', 'cron_syntax', 'hour'],
    ['0 7 31 2 *', 'cron_never', 'dom'],
    ['0 7 -1 * *', 'cron_syntax', 'dom'],
  ])('rechaza «%s» con %s', (expr, code, f) => {
    const e = cronProblem(expr)
    expect(e).toBeInstanceOf(CronError)
    expect([e?.code, e?.field]).toEqual([code, f])
  })

  it('una expresión demasiado larga no se analiza', () => {
    expect(cronProblem(`0 7 * * ${'1,'.repeat(60)}1`)?.code).toBe('cron_syntax')
  })

  it('31 de febrero con día de la semana sí vale (cualquiera de los dos)', () => {
    expect(cronProblem('0 7 31 2 1')).toBeNull()
  })
})

describe('próximas ejecuciones', () => {
  it('cada lunes a las 07:00 de Madrid (horario de invierno y de verano)', () => {
    // 21/12/2026 es lunes; a las 10:00 UTC ya pasó el de ese día
    expect(iso(nextFires('0 7 * * 1', MAD, new Date('2026-12-21T10:00:00Z'), 3))).toEqual([
      '2026-12-28T06:00:00.000Z',
      '2027-01-04T06:00:00.000Z',
      '2027-01-11T06:00:00.000Z',
    ])
    expect(iso(nextFires('0 7 * * 1', MAD, new Date('2027-06-01T00:00:00Z'), 2))).toEqual(['2027-06-07T05:00:00.000Z', '2027-06-14T05:00:00.000Z'])
  })

  it('es estrictamente posterior: a la hora exacta salta a la siguiente', () => {
    expect(iso(nextFires('0 * * * *', 'UTC', new Date('2026-12-21T10:00:00Z'), 2))).toEqual(['2026-12-21T11:00:00.000Z', '2026-12-21T12:00:00.000Z'])
    expect(iso(nextFires('15 * * * *', 'UTC', new Date('2026-12-21T10:14:59Z'), 1))).toEqual(['2026-12-21T10:15:00.000Z'])
  })

  it('la zona cambia la hora UTC', () => {
    const after = new Date('2026-12-21T00:00:00Z')
    expect(iso(nextFires('0 9 * * *', 'UTC', after, 1))).toEqual(['2026-12-21T09:00:00.000Z'])
    expect(iso(nextFires('0 9 * * *', 'America/New_York', after, 1))).toEqual(['2026-12-21T14:00:00.000Z'])
    expect(iso(nextFires('0 9 * * *', 'Asia/Kolkata', after, 1))).toEqual(['2026-12-21T03:30:00.000Z'])
  })

  it('cambio de hora de primavera en Madrid: una hora que no existe se salta', () => {
    // 28/03/2027 02:00 -> 03:00; las 02:30 no existen ese día
    expect(iso(nextFires('30 2 * * *', MAD, new Date('2027-03-27T12:00:00Z'), 3))).toEqual([
      '2027-03-29T00:30:00.000Z', // 02:30 CEST del 29
      '2027-03-30T00:30:00.000Z',
      '2027-03-31T00:30:00.000Z',
    ])
    // las 03:30 sí existen
    expect(iso(nextFires('30 3 * * *', MAD, new Date('2027-03-27T12:00:00Z'), 2))).toEqual(['2027-03-28T01:30:00.000Z', '2027-03-29T01:30:00.000Z'])
  })

  it('cambio de hora de otoño en Madrid: una hora repetida se ejecuta una sola vez', () => {
    // 31/10/2027 03:00 -> 02:00; las 02:30 pasan dos veces y cuenta la primera (CEST)
    expect(iso(nextFires('30 2 * * *', MAD, new Date('2027-10-30T12:00:00Z'), 3))).toEqual([
      '2027-10-31T00:30:00.000Z', // 02:30 CEST (primera pasada)
      '2027-11-01T01:30:00.000Z', // 02:30 CET del día siguiente
      '2027-11-02T01:30:00.000Z',
    ])
    // tras la primera pasada no vuelve a salir esa hora a las 01:30 UTC
    expect(iso(nextFires('30 2 * * *', MAD, new Date('2027-10-31T00:30:00Z'), 1))).toEqual(['2027-11-01T01:30:00.000Z'])
  })

  it('una programación horaria atraviesa el cambio de hora sin saltos de más', () => {
    const out = nextFires('0 * * * *', MAD, new Date('2027-03-28T00:00:00Z'), 4)
    expect(iso(out)).toEqual(['2027-03-28T01:00:00.000Z', '2027-03-28T02:00:00.000Z', '2027-03-28T03:00:00.000Z', '2027-03-28T04:00:00.000Z'])
  })

  it('día del mes y día de la semana: vale cualquiera de los dos', () => {
    // día 1 o lunes, a las 06:00 UTC; tras el 21/12 (lunes) llegan el 28 (lunes) y el 1/1
    expect(iso(nextFires('0 6 1 * 1', 'UTC', new Date('2026-12-21T07:00:00Z'), 3))).toEqual([
      '2026-12-28T06:00:00.000Z',
      '2027-01-01T06:00:00.000Z',
      '2027-01-04T06:00:00.000Z',
    ])
  })

  it('con un solo mes y un día, salta de año', () => {
    expect(iso(nextFires('0 0 29 2 *', 'UTC', new Date('2027-01-01T00:00:00Z'), 1))).toEqual(['2028-02-29T00:00:00.000Z'])
  })

  it('lanza CronError con una expresión o una zona no válidas', () => {
    expect(() => nextFires('* * * * *', 'UTC')).toThrow(CronError)
    expect(() => nextFires('0 7 * * *', 'No/Existe')).toThrow(CronError)
  })

  it('zonas', () => {
    expect(isValidTimeZone('Europe/Madrid')).toBe(true)
    expect(isValidTimeZone('Marte/Olimpo')).toBe(false)
    expect(isValidTimeZone(browserTimeZone())).toBe(true)
  })
})
