import { act, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { summary } from '@/features/machines/testkit'
import { renderApp } from '@/test/utils'
import type { AppNotification } from './api'
import NotificationsBell from './NotificationsBell'

const n = (over: Partial<AppNotification> & { id: string }): AppNotification => ({
  kind: 'machine_failed',
  payload: { case_id: 'c1', graph_id: 'g1', machine_run_id: 'mr1', machine_ref: 'core.domain_footprint', code: 'max_jobs' },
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

describe('avisos de machines que fallan', () => {
  it('dicen el motivo con el texto de machines.error y enlazan a la ejecución', async () => {
    fakeServer({
      ...machines,
      'GET /api/notifications': list([n({ id: '1' }), n({ id: '2', payload: { case_id: 'c1', graph_id: 'g1', machine_ref: 'core.x', code: 'inventado' } })]),
    })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 2/ }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/«Huella de dominio» ha terminado con un error: La machine pedía demasiados transforms/)).toBeInTheDocument()
    // un código que no conocemos no enseña el código crudo
    expect(within(dialog).getByText(/«core\.x» ha terminado con un error: /)).not.toHaveTextContent('inventado')
    const link = within(dialog).getByRole('link', { name: 'Ver la ejecución' })
    expect(link).toHaveAttribute('href', '/cases/c1/graphs/g1?machine_run=mr1')
    // sin id de ejecución el enlace abre el grafo
    expect(within(dialog).getByRole('link', { name: 'Abrir el grafo' })).toHaveAttribute('href', '/cases/c1/graphs/g1')
  })

  it('los avisos sin leer llevan un punto visible, y los leídos no', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' }), n({ id: '2', read_at: '2026-12-21T09:00:00Z' })]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 1/ }))
    const rows = within(await screen.findByRole('dialog')).getAllByRole('listitem')
    expect(rows[0]!.querySelector('span[aria-hidden].rounded-full.bg-accent')).not.toBeNull()
    expect(rows[1]!.querySelector('span[aria-hidden].rounded-full.bg-accent')).toBeNull()
  })
})

describe('foco y anuncios de la campana', () => {
  it('al sacar el foco de la campana con Tab, la lista se cierra', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1', kind: 'schedule_diff', payload: {} })]) })
    const u = userEvent.setup()
    renderApp(
      <>
        <NotificationsBell />
        <button>otro</button>
      </>,
    )
    await u.click(await screen.findByRole('button', { name: /Avisos: 1/ }))
    const dialog = await screen.findByRole('dialog')
    await u.tab() // «Marcar todo como leído»
    await u.tab() // «Marcar como leído» del aviso
    expect(dialog).toContainElement(document.activeElement as HTMLElement)
    await u.tab()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('anuncia los avisos nuevos con una región viva, pero no el recuento de la primera carga', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let items = [n({ id: '1' }), n({ id: '2' })]
    fakeServer({ ...machines, 'GET /api/notifications': () => list(items) })
    renderApp(<NotificationsBell />)
    await screen.findByRole('button', { name: 'Avisos: 2 sin leer' })
    const live = screen.getAllByRole('status').find((el) => el.classList.contains('sr-only'))!
    expect(live).toHaveTextContent('')
    items = [n({ id: '3' }), ...items]
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    await screen.findByRole('button', { name: 'Avisos: 3 sin leer' })
    expect(live).toHaveTextContent('Tienes 1 aviso nuevo.')
  })

  it('axe no encuentra fallos con avisos de varios tipos', async () => {
    fakeServer({ ...machines, 'GET /api/notifications': list([n({ id: '1' }), n({ id: '2', kind: 'prompt_pending', payload: { case_id: 'c1', graph_id: 'g1', machine_run_id: 'mr1' } }), n({ id: '3', kind: 'trigger_skipped', payload: { reason: 'resumed', skipped_ops: 4 } })]) })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos: 3/ }))
    await screen.findAllByText(/cambios del grafo/)
    expect(await axeViolations()).toEqual([])
  })
})
