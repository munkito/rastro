import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import type { AgentRequest } from './api'
import { AgentRequestsPage } from './AgentRequestsPage'
import { request } from './testkit'

afterEach(() => vi.restoreAllMocks())

const { entities: _e, ...base } = request()
void _e
/** La solicitud como sale en la lista: sin entidades, con su recuento. */
const item = (over: Partial<AgentRequest> = {}): AgentRequest => ({ ...base, entity_count: 1, ...over })
const page = (route = '/agent-requests') =>
  renderApp(
    <Routes>
      <Route path="/agent-requests" element={<AgentRequestsPage />} />
    </Routes>,
    route,
  )

describe('página «Solicitudes del agente»', () => {
  it('pendientes primero, con tiempo restante y motivos; el historial debajo con su estado en texto', async () => {
    fakeServer({
      'GET /api/agent-requests?': {
        body: {
          pending: 1,
          items: [
            item(),
            item({ id: 'r2', status: 'rejected', decided_at: new Date().toISOString() }),
            item({ id: 'r3', status: 'expired' }),
            item({ id: 'r4', status: 'cancelled' }),
            item({ id: 'r5', status: 'failed', error_code: 'quota_exceeded' }),
            item({ id: 'r6', status: 'approved', run_id: 'run1' }),
            item({ id: 'r7', kind: 'machine', transform_name: 'DNS completo', transform: null, machine: { ref: 'osint.dns', display_name: 'DNS completo', definition_sha256: 'x' }, status: 'approved', reasons: ['machine'] }),
          ],
        },
      },
    })
    page()
    await screen.findByRole('timer')
    const pending = screen.getByRole('heading', { name: 'Pendientes' })
    const list = pending.closest('div')!.parentElement!
    expect(within(list).getAllByText('Filtraciones de correo sobre 1 entidad')).toHaveLength(1)
    expect(within(list).getByRole('timer')).toHaveTextContent(/Caduca en \d+:\d\d/)
    expect(within(list).getByText('Datos personales')).toBeInTheDocument()
    expect(within(list).getByText('Gasta cuota')).toBeInTheDocument()
    const hist = screen.getByRole('heading', { name: 'Historial' }).closest('div')!.parentElement!
    for (const s of ['Rechazada', 'Caducada', 'Cancelada', 'Falló', 'Aprobada']) expect(within(hist).getAllByText(s).length).toBeGreaterThan(0)
    expect(within(hist).getByText('Machine DNS completo sobre 1 entidad')).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })

  it('sin pendientes dice «No hay solicitudes pendientes»', async () => {
    fakeServer({ 'GET /api/agent-requests?': { body: { items: [], pending: 0 } } })
    page()
    expect(await screen.findByText('No hay solicitudes pendientes.')).toBeInTheDocument()
  })

  it('«Revisar» abre el diálogo con los parámetros congelados y el foco inicial en «Rechazar»', async () => {
    fakeServer({ 'GET /api/agent-requests/r1': { body: request() }, 'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } } })
    const u = userEvent.setup()
    page()
    await u.click(await screen.findByRole('button', { name: /Revisar la solicitud/ }))
    const dialog = await screen.findByRole('dialog', { name: /Aprobar «Filtraciones de correo»/ })
    expect(await within(dialog).findByText('ana@example.com')).toBeInTheDocument()
    expect(within(dialog).getByText('rastro.EmailAddress')).toBeInTheDocument()
    expect(within(dialog).getByText('Transform Filtraciones de correo (versión 1.0.0)')).toBeInTheDocument()
    expect(within(dialog).getByText('region: eu')).toBeInTheDocument()
    expect(within(dialog).getByText('12')).toBeInTheDocument()
    expect(within(dialog).getByText('Los datos de esta fuente son personales.')).toBeInTheDocument()
    expect(within(dialog).getByRole('link', { name: 'Grafo 1' })).toHaveAttribute('href', '/cases/c1/graphs/g1')
    expect(within(dialog).getByText('Motivo que da el agente (sin verificar)')).toBeInTheDocument()
    expect(within(dialog).getByText('Comprobar si el correo aparece en filtraciones')).toBeInTheDocument()
    const reject = within(dialog).getByRole('button', { name: 'Rechazar' })
    await waitFor(() => expect(reject).toHaveFocus())
    expect(within(dialog).getByRole('button', { name: 'Aprobar y ejecutar' })).not.toHaveFocus()
    expect(await axeViolations()).toEqual([])
  })

  it('el motivo del agente y los valores se muestran como texto plano, nunca como HTML', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': {
        body: request({ reason_text: '<img src=x onerror=alert(1)> <a href="https://evil.example">pulsa</a>', entities: [{ id: 'e1', type_id: 'rastro.Phrase', value: '<b>negrita</b>' }] }),
      },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/<img src=x onerror=alert\(1\)>/)).toBeInTheDocument()
    expect(dialog.querySelector('img')).toBeNull()
    expect(within(dialog).queryByRole('link', { name: 'pulsa' })).toBeNull()
    expect(within(dialog).getByText('<b>negrita</b>')).toBeInTheDocument()
  })

  it('el enlace `approve_url` del MCP (`?id=`) abre la solicitud y el foco empieza en «Rechazar»', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    page('/agent-requests?id=r1')
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Rechazar' })).toHaveFocus())
  })

  it('una machine enseña sus pasos de confirmación y sus disclaimers', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': {
        body: request({ kind: 'machine', transform: null, entities: [], machine: { ref: 'osint.dns', display_name: 'DNS completo', definition_sha256: 'x' }, reasons: ['machine', 'disclaimer'], transform_name: 'DNS completo', confirm_steps: [{ id: 'steps/0', name: 'Buscar en HIBP', ref: 'core.hibp.email_breaches', reasons: ['personal_data'] }], disclaimers: [{ id: 'd1', text: 'Aviso de la fuente HIBP' }], disclaimer: null }),
      },
      'GET /api/agent-requests?': { body: { items: [], pending: 1 } },
    })
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog', { name: 'Aprobar la machine «DNS completo»' })
    expect(await within(dialog).findByText('Buscar en HIBP')).toBeInTheDocument()
    expect(within(dialog).getByText('Aviso de la fuente HIBP')).toBeInTheDocument()
    expect(within(dialog).getByText('Machine', { selector: 'span' })).toBeInTheDocument()
  })

  it('aprobar: POST con CSRF, cierra, avisa y el foco vuelve a la fila', async () => {
    let decided = false
    const srv = fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'POST /api/agent-requests/r1/approve': () => ((decided = true), { body: request({ status: 'approved', run_id: 'run1' }) }),
      'GET /api/agent-requests?': () => ({ body: { pending: decided ? 0 : 1, items: [item(decided ? { status: 'approved', run_id: 'run1', decided_at: new Date().toISOString() } : {})] } }),
    })
    const u = userEvent.setup()
    page()
    await u.click(await screen.findByRole('button', { name: /Revisar la solicitud/ }))
    const dialog = await screen.findByRole('dialog')
    await u.click(await within(dialog).findByRole('button', { name: 'Aprobar y ejecutar' }))
    expect(await screen.findByText('Solicitud aprobada: se ha puesto en marcha.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(srv.sent('POST')).toHaveLength(1)
    const init = srv.fn.mock.calls.find((c) => (c[1] as RequestInit | undefined)?.method === 'POST')![1] as RequestInit
    expect((init.headers as Record<string, string>)['X-Rastro-CSRF']).toBe('1')
    await waitFor(() => expect(screen.getByRole('button', { name: /Ver la solicitud/ })).toHaveFocus())
  })

  it('rechazar: POST a /reject y aviso de que no se ejecutó nada', async () => {
    const srv = fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'POST /api/agent-requests/r1/reject': { body: request({ status: 'rejected' }) },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    const u = userEvent.setup()
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog')
    await u.click(await within(dialog).findByRole('button', { name: 'Rechazar' }))
    expect(await screen.findByText('Solicitud rechazada: no se ha ejecutado nada.')).toBeInTheDocument()
    expect(srv.sent('POST /api/agent-requests/r1/reject')).toHaveLength(1)
  })

  it('al aprobar, una solicitud que queda «failed» dice el motivo del contrato', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'POST /api/agent-requests/r1/approve': { body: request({ status: 'failed', error_code: 'legal_basis_required' }) },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    const u = userEvent.setup()
    page('/agent-requests?request=r1')
    await u.click(await screen.findByRole('button', { name: 'Aprobar y ejecutar' }))
    expect(await screen.findByText(/no se pudo ejecutar: El caso necesita una base jurídica/)).toBeInTheDocument()
  })

  it.each([
    ['request_not_pending', /ya no está pendiente/],
  ])('el 409 %s cierra el diálogo y lo explica', async (detail, text) => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request() },
      'POST /api/agent-requests/r1/approve': { status: 409, body: { detail, status: 'rejected' } },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    const u = userEvent.setup()
    page('/agent-requests?request=r1')
    await u.click(await screen.findByRole('button', { name: 'Aprobar y ejecutar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it.each(['expired', 'cancelled', 'rejected', 'approved'] as const)('una solicitud %s no se puede aprobar ni rechazar', async (status) => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ status, expires_at: new Date(Date.now() - 60_000).toISOString() }) },
      'GET /api/agent-requests?': { body: { items: [item({ status })], pending: 0 } },
    })
    page('/agent-requests?request=r1')
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText('ana@example.com')
    expect(within(dialog).queryByRole('button', { name: 'Aprobar y ejecutar' })).toBeNull()
    expect(within(dialog).queryByRole('button', { name: 'Rechazar' })).toBeNull()
    expect(within(dialog).getByRole('button', { name: 'Cerrar' })).toBeInTheDocument()
  })

  it('si caduca con el diálogo abierto, lo cierra con un aviso y no llega a aprobar', async () => {
    const srv = fakeServer({
      'GET /api/agent-requests/r1': { body: request({ expires_at: new Date(Date.now() + 1200).toISOString() }) },
      'GET /api/agent-requests?': { body: { items: [item()], pending: 1 } },
    })
    page('/agent-requests?request=r1')
    await screen.findByRole('button', { name: 'Aprobar y ejecutar' })
    expect(await screen.findByText(/ha caducado mientras la revisabas/, undefined, { timeout: 4000 })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(srv.sent('POST')).toHaveLength(0)
  })

  it('en el último minuto el tiempo restante cambia de texto y de color', async () => {
    fakeServer({ 'GET /api/agent-requests?': { body: { items: [item({ expires_at: new Date(Date.now() + 30_000).toISOString() })], pending: 1 } } })
    page()
    const timer = await screen.findByRole('timer')
    expect(timer).toHaveTextContent('Caduca en menos de un minuto')
    expect(timer).toHaveClass('text-warn')
    expect(timer).toHaveAttribute('aria-live', 'off')
  })

  it('un error de carga se dice con un aviso', async () => {
    fakeServer({ 'GET /api/agent-requests?': { status: 500, body: { detail: 'boom' } } })
    page()
    expect(await screen.findByText('No se pudieron cargar las solicitudes.')).toBeInTheDocument()
  })
})
