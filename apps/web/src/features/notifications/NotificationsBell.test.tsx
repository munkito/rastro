import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { summary } from '@/features/machines/testkit'
import { renderApp } from '@/test/utils'
import type { AppNotification } from './api'
import NotificationsBell from './NotificationsBell'
import { notificationLink, notificationText, relativeTime } from './describe'
import i18n from '@/i18n'

const n = (over: Partial<AppNotification> & { id: string }): AppNotification => ({
  kind: 'schedule_diff',
  payload: { case_id: 'c1', graph_id: 'g1', machine_run_id: 'mr1', machine_ref: 'core.domain_footprint', counts: { new: 3, gone: 1, produced: 40 } },
  created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  read_at: null,
  ...over,
})
const list = (items: AppNotification[], unread = items.filter((i) => !i.read_at).length) => ({ body: { items, unread } })
const machines = { 'GET /api/machines': { body: [summary()] } }

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('campana de avisos', () => {
  it('sin avisos no pone contador y la lista dice que no hay', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    const bell = await screen.findByRole('button', { name: 'Avisos' })
    expect(bell).toHaveAttribute('aria-expanded', 'false')
    await u.click(bell)
    expect(await screen.findByText('No tienes avisos')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Marcar todo como leído' })).toBeDisabled()
  })

  it('el contador y el nombre accesible dicen cuántos hay sin leer', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' }), n({ id: '2' })], 2) })
    renderApp(<NotificationsBell />)
    const bell = await screen.findByRole('button', { name: 'Avisos: 2 sin leer' })
    expect(within(bell).getByText('2')).toHaveAttribute('aria-hidden', 'true')
  })

  it('un solo aviso sin leer usa el singular, y de 100 en adelante pone 99+', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' })], 1) })
    const { unmount } = renderApp(<NotificationsBell />)
    expect(await screen.findByRole('button', { name: 'Avisos: 1 sin leer' })).toBeInTheDocument()
    unmount()
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' })], 250) })
    renderApp(<NotificationsBell />)
    expect(await screen.findByText('99+')).toBeInTheDocument()
  })

  it('sondea cada 60 s', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let unread = 0
    const srv = fakeServer({ ...machines, 'GET /api/notifications': () => list(unread ? [n({ id: '1' })] : [], unread) })
    renderApp(<NotificationsBell />)
    await screen.findByRole('button', { name: 'Avisos' })
    expect(srv.sent('GET /api/notifications')).toHaveLength(1)
    await act(() => vi.advanceTimersByTimeAsync(30_000))
    expect(srv.sent('GET /api/notifications')).toHaveLength(1)
    unread = 1
    await act(() => vi.advanceTimersByTimeAsync(31_000))
    expect(await screen.findByRole('button', { name: 'Avisos: 1 sin leer' })).toBeInTheDocument()
    expect(srv.sent('GET /api/notifications')).toHaveLength(2)
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(srv.sent('GET /api/notifications')).toHaveLength(3)
  })

  it('la lista dice qué pasó en llano, con la machine, la fecha relativa y el enlace al grafo y a la ejecución', async () => {
    fakeServer({
      ...machines,
      'GET /api/notifications': list([
        n({ id: '1' }),
        n({ id: '2', kind: 'prompt_pending', read_at: '2026-12-21T09:00:00Z' }),
        n({ id: '3', kind: 'schedule_stopped', payload: { case_id: 'c1', graph_id: 'g1', machine_ref: 'core.x', reason: 'legal_basis' } }),
        n({ id: '4', kind: 'inventado', payload: {} }),
        n({ id: '5', kind: 'trigger_skipped', payload: { machine_ref: 'core.x', reason: 'lagging', skipped_ops: 9 } }),
      ]),
    })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 4 sin leer/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Avisos' })
    expect(await within(dialog).findByText(/«Huella de dominio» se ha ejecutado: 3 nuevas y 1 desaparecida\./)).toBeInTheDocument()
    expect(within(dialog).getByText('«Huella de dominio» espera tu respuesta para seguir.')).toBeInTheDocument()
    expect(within(dialog).getByText('La programación de «core.x» se ha detenido: el caso perdió su base jurídica.')).toBeInTheDocument()
    expect(within(dialog).getByText('Tienes un aviso nuevo.')).toBeInTheDocument()
    expect(within(dialog).getByText('«core.x»: se han saltado 9 cambios del grafo porque los triggers iban retrasados. Si los necesitas, lanza la machine a mano sobre esas entidades.')).toBeInTheDocument()
    expect(within(dialog).getAllByText('hace 5 minutos')).toHaveLength(5)
    // el enlace dice qué hace según el aviso: ver el resultado, responder o abrir el grafo
    const links = within(dialog).getAllByRole('link')
    expect(links.map((l) => [l.textContent, l.getAttribute('href')])).toEqual([
      ['Abrir el grafo', '/cases/c1/graphs/g1?machine_run=mr1'],
      ['Responder', '/cases/c1/graphs/g1?machine_run=mr1'],
      ['Abrir el grafo', '/cases/c1/graphs/g1'],
    ])
  })

  it('marcar uno como leído lo manda a la API y baja el contador; marcar todo lo deja a cero', async () => {
    // el servidor recuerda lo marcado, como el real
    const read = new Set<string>()
    const srv = fakeServer({
      ...machines,
      'GET /api/notifications': () => list([n({ id: '1' }), n({ id: '2', kind: 'machine_failed' })].map((x) => (read.has(x.id) ? { ...x, read_at: '2026-12-21T09:00:00Z' } : x))),
      'POST /api/notifications/1/read': () => (read.add('1'), { status: 204 }),
      'POST /api/notifications/read-all': () => (read.add('1').add('2'), { status: 204 }),
    })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: 'Avisos: 2 sin leer' }))
    const dialog = await screen.findByRole('dialog')
    await u.click((await within(dialog).findAllByRole('button', { name: /^Marcar como leído:/ }))[0]!)
    await waitFor(() => expect(srv.sent('POST /api/notifications/1/read')).toHaveLength(1))
    expect(srv.sent('POST')[0]!.body).toBeUndefined()
    expect(await screen.findByRole('button', { name: 'Avisos: 1 sin leer' })).toBeInTheDocument()
    await u.click(within(dialog).getByRole('button', { name: 'Marcar todo como leído' }))
    await waitFor(() => expect(srv.sent('POST /api/notifications/read-all')).toHaveLength(1))
    expect(await screen.findByRole('button', { name: 'Avisos' })).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: /^Marcar como leído:/ })).toBeNull()
  })

  it('abrir el enlace de un aviso sin leer lo marca como leído y cierra la lista', async () => {
    const srv = fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' })]), 'POST /api/notifications/1/read': { status: 204 } })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 1/ }))
    await u.click(await screen.findByRole('link', { name: 'Abrir el grafo' }))
    await waitFor(() => expect(srv.sent('POST /api/notifications/1/read')).toHaveLength(1))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('con el teclado: Intro abre, el foco entra en la lista y Escape cierra devolviendo el foco', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' })]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    const bell = await screen.findByRole('button', { name: /Avisos: 1/ })
    await u.tab()
    expect(bell).toHaveFocus()
    await u.keyboard('{Enter}')
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveFocus()
    await u.tab()
    expect(within(dialog).getByRole('button', { name: 'Marcar todo como leído' })).toHaveFocus()
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(bell).toHaveFocus()
  })

  it('un clic fuera cierra la lista', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: 'Avisos' }))
    await screen.findByRole('dialog')
    await u.click(document.body)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('si la API falla lo dice dentro de la lista, sin contador', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': { status: 500, body: { detail: 'x' } } })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: 'Avisos' }))
    expect(await screen.findByText('No se han podido cargar los avisos.', {}, { timeout: 4000 })).toBeInTheDocument()
  })

  it('axe no encuentra fallos con la lista abierta', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' }), n({ id: '2', read_at: '2026-12-21T09:00:00Z' })]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 1/ }))
    await screen.findAllByText(/se ha ejecutado/)
    expect(await axeViolations()).toEqual([])
  })
})

describe('textos de los avisos', () => {
  const t = i18n.getFixedT('es')
  const name = (r?: string) => r ?? 'una machine'
  it('sin machine ni recuentos no rompe y nunca pone valores de entidades', () => {
    expect(notificationText(t, n({ id: 'x', payload: {} }), name)).toBe('«una machine» se ha ejecutado: 0 nuevas y 0 desaparecidas.')
    expect(notificationText(t, n({ id: 'x', kind: 'trigger_disabled', payload: { reason: 'access_lost' } }), name)).toContain('se perdió el acceso al caso')
    expect(notificationText(t, n({ id: 'x', kind: 'trigger_disabled', payload: { reason: '<script>' } }), name)).toContain('motivo desconocido')
  })
  it('sin case_id o sin graph_id no hay enlace', () => {
    expect(notificationLink(n({ id: 'x', payload: { graph_id: 'g1' } }))).toBeNull()
    expect(notificationLink(n({ id: 'x', payload: { case_id: 'c1' } }))).toBeNull()
    expect(notificationLink(n({ id: 'x', payload: { case_id: 'c/1', graph_id: 'g 1' } }))).toBe('/cases/c%2F1/graphs/g%201')
  })
  it('fechas relativas', () => {
    const now = Date.parse('2026-12-21T10:00:00Z')
    expect(relativeTime('2026-12-21T09:59:50Z', 'es', now)).toBe('ahora')
    expect(relativeTime('2026-12-21T07:00:00Z', 'es', now)).toBe('hace 3 horas')
    expect(relativeTime('2026-12-19T10:00:00Z', 'es', now)).toBe('anteayer')
    expect(relativeTime('2026-12-21T07:00:00Z', 'en', now)).toBe('3 hours ago')
  })
})
