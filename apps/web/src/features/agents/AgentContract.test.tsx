import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeServer } from '@/features/machines/fakeServer'
import NotificationsBell from '@/features/notifications/NotificationsBell'
import { notificationText } from '@/features/notifications/describe'
import { renderApp } from '@/test/utils'
import i18n from '@/i18n'
import { AgentRequestsPage } from './AgentRequestsPage'
import { agentCodeText } from './format'
import { request } from './testkit'
import './texts'

afterEach(() => vi.restoreAllMocks())

const page = (route = '/agent-requests') =>
  renderApp(
    <Routes>
      <Route path="/agent-requests" element={<AgentRequestsPage />} />
    </Routes>,
    route,
  )

describe('contrato F7.md: nombres en lugar de ids', () => {
  it('la lista y el diálogo enseñan transform_name y graph_name (con enlace al grafo)', async () => {
    const r = request({ transform_name: 'Filtraciones de un correo', graph_name: 'Grafo del fraude', transform: { id: 'core.hibp.email_breaches', version: '1.0.0', display_name: 'otro nombre' } })
    const { entities: _e, ...base } = r
    void _e
    fakeServer({ 'GET /api/agent-requests/r1': { body: r }, 'GET /api/agent-requests?': { body: { items: [{ ...base, entity_count: 2 }], pending: 1 } } })
    const u = userEvent.setup()
    page()
    expect(await screen.findByText('Filtraciones de un correo sobre 2 entidades')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: /Revisar la solicitud/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Aprobar «Filtraciones de un correo»' })
    const link = await within(dialog).findByRole('link', { name: 'Grafo del fraude' })
    expect(link).toHaveAttribute('href', '/cases/c1/graphs/g1')
    expect(dialog.textContent).not.toContain('g1 ')
  })

  it('el aviso de la campana usa transform_name (no hay nombre de grafo)', async () => {
    const n = { id: 'n1', kind: 'agent_request', payload: { request_id: 'r1', kind: 'transform', transform_id: 'core.hibp.email_breaches', transform_name: 'Filtraciones de un correo', entity_count: 3 }, created_at: new Date().toISOString(), read_at: null }
    fakeServer({ 'GET /api/notifications': { body: { items: [n, { ...n, id: 'n2', payload: { request_id: 'r2', kind: 'machine', machine_ref: 'osint.dns', transform_name: 'DNS completo' } }], unread: 2 } }, 'GET /api/machines': { body: [] } })
    const u = userEvent.setup()
    renderApp(<NotificationsBell />)
    await u.click(await screen.findByRole('button', { name: /Avisos/ }))
    expect(await screen.findByText('El agente propone ejecutar «Filtraciones de un correo» sobre 3 entidades.')).toBeInTheDocument()
    expect(screen.getByText('El agente propone ejecutar la machine «DNS completo».')).toBeInTheDocument()
  })

  it('sin transform_name en el aviso cae en el id', () => {
    const text = notificationText(i18n.t.bind(i18n), { id: 'n', kind: 'agent_request', payload: { kind: 'transform', transform_id: 'core.x', entity_count: 1 }, created_at: '', read_at: null }, () => '')
    expect(text).toContain('core.x')
  })

  it('machine: los pasos salen por su name y no se repiten dos pasos del mismo transform', async () => {
    const steps = [
      { id: 'steps/0', name: 'Buscar en HIBP', ref: 'core.hibp.email_breaches', reasons: ['personal_data' as const] },
      { id: 'steps/2', name: 'Buscar en HIBP', ref: 'core.hibp.email_breaches', reasons: ['api_key' as const] },
    ]
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ kind: 'machine', transform: null, entities: [], transform_name: 'DNS completo', machine: { ref: 'osint.dns', display_name: 'x', definition_sha256: 'x' }, confirm_steps: steps, disclaimers: [{ id: 'core.hibp.email_breaches', text: 'Aviso HIBP' }], disclaimer: null }) },
      'GET /api/agent-requests?': { body: { items: [], pending: 1 } },
    })
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog', { name: 'Aprobar la machine «DNS completo»' })
    expect(await within(dialog).findAllByText('Buscar en HIBP')).toHaveLength(2)
    expect(within(dialog).getByText('Aviso HIBP')).toBeInTheDocument()
  })
})

describe('códigos de error nuevos', () => {
  const CODES = ['agent_access_disabled', 'case_closed', 'token_inactive', 'request_stale'] as const
  it.each(CODES)('%s tiene texto propio en es y en en', async (code) => {
    const t = i18n.getFixedT('es')
    const es = agentCodeText(t, code)
    expect(es).not.toBe(t('agents.error.unknown'))
    const en = agentCodeText(i18n.getFixedT('en'), code)
    expect(en).not.toBe(i18n.getFixedT('en')('agents.error.unknown'))
    expect(en).not.toBe(es)
  })

  it.each([
    ['agent_access_disabled', /«Acceso del agente»/],
    ['case_closed', /caso está cerrado/],
    ['token_inactive', /token del agente caducó/],
    ['request_stale', /ha(n)? cambiado/],
  ] as const)('aprobar una solicitud que queda «failed» con %s lo dice en llano', async (code, re) => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'POST /api/agent-requests/r1/approve': { body: request({ status: 'failed', error_code: code }) },
      'GET /api/agent-requests?': { body: { items: [], pending: 1 } },
    })
    const u = userEvent.setup()
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog')
    await u.click(await within(dialog).findByRole('button', { name: 'Aprobar y ejecutar' }))
    expect(await screen.findByText(re)).toBeInTheDocument()
  })
})
