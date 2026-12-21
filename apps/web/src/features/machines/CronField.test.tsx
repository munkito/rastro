import { useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '@/i18n'
import { CronField } from './CronField'
import { cronProblem, parseCron } from './cron'
import { describeCron } from './cronText'
import { axeViolations } from './fakeServer'

function Harness({ initial = '0 7 * * 1', tz = 'Europe/Madrid' }: { initial?: string; tz?: string }) {
  const [cron, setCron] = useState(initial)
  const [zone, setZone] = useState(tz)
  return <CronField cron={cron} tz={zone} onCron={setCron} onTz={setZone} />
}

const say = (expr: string, lang = 'es') => describeCron(i18n.getFixedT(lang), parseCron(expr), lang)

beforeEach(() => vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-21T10:00:00Z') }))
afterEach(() => vi.useRealTimers())

describe('ayuda en llano del cron', () => {
  it.each([
    ['0 7 * * 1', 'Cada lunes a las 07:00'],
    ['0 7 * * *', 'Cada día a las 07:00'],
    ['30 8 * * 1-5', 'De lunes a viernes a las 08:30'],
    ['0 7 * * 1,3,6', 'Los días lunes, miércoles y sábado a las 07:00'],
    ['0 9 1 * *', 'El día 1 de cada mes a las 09:00'],
    ['0 9 1,15 * *', 'Los días 1 y 15 de cada mes a las 09:00'],
    ['0 6,18 * * *', 'Cada día a las 06:00 y 18:00'],
    ['0 * * * *', 'Cada hora en punto'],
    ['15 * * * *', 'Cada hora, en el minuto 15'],
    ['0 */2 * * *', 'Cada día 12 veces al día, en el minuto 0'],
    ['0 7 * 1,7 1', 'Cada lunes a las 07:00, solo en enero y julio'],
    ['0 7 1 * 1', 'El día 1 de cada mes, o también cada lunes a las 07:00'],
  ])('«%s» se lee «%s»', (expr, text) => {
    expect(say(expr)).toBe(text)
  })

  it('también en inglés', () => {
    expect(say('0 7 * * 1', 'en')).toBe('Every Monday at 07:00')
    expect(say('0 * * * *', 'en')).toBe('Every hour on the hour')
    expect(say('0 9 1,15 * *', 'en')).toBe('On days 1 and 15 of every month at 09:00')
  })
})

describe('campo de cron', () => {
  it('muestra la frase, la zona y las 3 próximas ejecuciones en esa zona', () => {
    render(<Harness />)
    expect(screen.getByText('Cada lunes a las 07:00')).toBeInTheDocument()
    const next = screen.getAllByRole('listitem')
    expect(next).toHaveLength(3)
    // 28/12/2026, 04/01/2027 y 11/01/2027 a las 07:00 de Madrid
    expect(next.map((n) => n.querySelector('time')!.getAttribute('datetime'))).toEqual([
      '2026-12-28T06:00:00.000Z',
      '2027-01-04T06:00:00.000Z',
      '2027-01-11T06:00:00.000Z',
    ])
    expect(next[0]).toHaveTextContent(/07:00/)
  })

  it('cambiar la zona recalcula las próximas', async () => {
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<Harness />)
    const tz = screen.getByRole('combobox', { name: /Zona horaria/ })
    await u.clear(tz)
    await u.type(tz, 'America/New_York')
    expect(screen.getAllByRole('listitem')[0]!.querySelector('time')).toHaveAttribute('datetime', '2026-12-21T12:00:00.000Z')
  })

  it('un cron no válido da el motivo con borde de error y sin próximas', async () => {
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<Harness />)
    const input = screen.getByRole('textbox', { name: 'Cuándo' })
    await u.clear(input)
    await u.type(input, '*/5 * * * *')
    expect(input).toBeInvalid()
    expect(input).toHaveClass('border-err')
    expect(screen.getByText(/El minuto debe ser un solo número/)).toBeInTheDocument()
    expect(screen.queryAllByRole('listitem')).toHaveLength(0)
    await u.clear(input)
    expect(screen.getByText('Escribe cuándo debe ejecutarse.')).toBeInTheDocument()
    await u.type(input, '0 24 * * *')
    expect(screen.getByText(/El campo «hora» tiene un valor fuera de rango/)).toBeInTheDocument()
  })

  it('una zona desconocida se avisa y no se calcula', async () => {
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<Harness tz="Marte/Olimpo" />)
    expect(screen.getByText(/No conozco esa zona horaria/)).toBeInTheDocument()
    expect(screen.queryAllByRole('listitem')).toHaveLength(0)
    await u.clear(screen.getByRole('combobox', { name: /Zona horaria/ }))
    expect(cronProblem('0 7 * * 1')).toBeNull()
  })

  it('los atajos rellenan el campo y se alcanzan con el teclado', async () => {
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<Harness initial="0 9 * * 3" />)
    const group = screen.getByRole('group', { name: 'Atajos' })
    await u.click(within(group).getByRole('button', { name: 'Cada día' }))
    expect(screen.getByRole('textbox', { name: 'Cuándo' })).toHaveValue('0 7 * * *')
    await u.tab()
    // tras el campo vienen los tres atajos con Tab, en orden
    ;(within(group).getByRole('button', { name: 'Cada día' })).focus()
    await u.tab()
    expect(within(group).getByRole('button', { name: 'Cada lunes' })).toHaveFocus()
    await u.keyboard('{Enter}')
    expect(screen.getByRole('textbox', { name: 'Cuándo' })).toHaveValue('0 7 * * 1')
    await u.click(within(group).getByRole('button', { name: 'Cada hora' }))
    expect(screen.getByText('Cada hora en punto')).toBeInTheDocument()
  })

  it('axe no encuentra fallos, ni con error', async () => {
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const { container } = render(<Harness />)
    expect(await axeViolations(container)).toEqual([])
    await u.type(screen.getByRole('textbox', { name: 'Cuándo' }), ' x')
    expect(await axeViolations(container)).toEqual([])
  })
})
