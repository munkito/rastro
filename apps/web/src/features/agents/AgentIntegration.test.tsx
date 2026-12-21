import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuditPage } from '@/features/admin/AuditPage'
import { fakeServer } from '@/features/machines/fakeServer'
import NotificationsBell from '@/features/notifications/NotificationsBell'
import type { AppNotification } from '@/features/notifications/api'
import { renderApp } from '@/test/utils'
import { AgentRequestsNavLink } from './AgentRequestsNavLink'

afterEach(() => vi.restoreAllMocks())

const notif = (over: Partial<AppNotification> = {}): AppNotification => ({
  id: 'n1', kind: 'agent_request',
  payload: { request_id: 'r1', case_id: 'c1', graph_id: 'g1', kind: 'transform', transform_id: 'core.hibp.email_breaches', entity_count: 3, reasons: ['personal_data'], token_name: 'Claude Code', expires_at: '2026-12-22T10:00:00Z' } as never,
  created_at: new Date(Date.now() - 60_000).toISOString(), read_at: null, ...over,
})

describe('aviso «agent_request» en la campana', () => {
  it('dice qué propone el agente y «Revisar» abre el diálogo de la solicitud', async () => {
    fakeServer({ 'GET /api/notifications': { body: { items: [notif(), notif({ id: 'n2', payload: { request_id: 'r2', kind: 'machine', machine_ref: 'osint.dns' } as never })], unread: 2 } }, 'GET /api/machines': { body: [] } })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos/ }))
    expect(await screen.findByText('El agente propone ejecutar «core.hibp.email_breaches» sobre 3 entidades.')).toBeInTheDocument()
    expect(screen.getByText(/El agente propone ejecutar la machine/)).toBeInTheDocument()
    const links = screen.getAllByRole('link', { name: 'Revisar' })
    expect(links[0]).toHaveAttribute('href', '/agent-requests?request=r1')
    expect(links[1]).toHaveAttribute('href', '/agent-requests?request=r2')
  })
})

describe('enlace «Solicitudes del agente» del menú', () => {
  it('muestra el número de pendientes y lo dice en su nombre accesible', async () => {
    fakeServer({ 'GET /api/agent-requests?': { body: { items: [], pending: 2 } } })
    renderApp(<AgentRequestsNavLink />)
    expect(await screen.findByRole('link', { name: 'Solicitudes del agente (2 pendientes)' })).toHaveAttribute('href', '/agent-requests')
  })

  it('sin pendientes, ni contador ni nombre extra', async () => {
    fakeServer({ 'GET /api/agent-requests?': { body: { items: [], pending: 0 } } })
    renderApp(<AgentRequestsNavLink />)
    expect(await screen.findByRole('link', { name: 'Solicitudes del agente' })).toBeInTheDocument()
  })
})

describe('auditoría de agentes', () => {
  it('filtra por tipo de actor y marca las entradas de agente con el nombre del token', async () => {
    const srv = fakeServer({
      'GET /api/cases': { body: [] },
      'GET /api/audit': {
        body: [
          { id: 2, at: '2026-12-22T10:00:00Z', actor: 'ana', actor_kind: 'agent', action: 'transform.run', case_id: null, target: 'g1', details: { agent: { token_id: 't1', token_name: 'Claude Code portátil', tool: 'run_transform', request_id: 'r1' } } },
          { id: 1, at: '2026-12-22T09:00:00Z', actor: 'ana', actor_kind: 'user', action: 'case.created', case_id: null, target: 'c1', details: null },
        ],
      },
    })
    const u = userEvent.setup()
    renderApp(<AuditPage />)
    const row = (await screen.findByText('transform.run')).closest('tr')!
    expect(within(row).getByText('Agente')).toBeInTheDocument()
    expect(within(row).getByText('Claude Code portátil')).toBeInTheDocument()
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de actor' }), 'agent')
    await screen.findByText('transform.run')
    expect(srv.sent('GET /api/audit').some((c) => c.url.includes('actor_kind=agent'))).toBe(true)
  })
})
