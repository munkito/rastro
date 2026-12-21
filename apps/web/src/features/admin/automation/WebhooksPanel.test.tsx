import { QueryClient } from '@tanstack/react-query'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import type { Webhook } from './api'
import { urlProblem } from './WebhookCreateDialog'
import { WebhooksPanel } from './WebhooksPanel'

const SECRET = 'K3y_S3cr3t0-d3-pru3ba_Q1w2E3r4T5y6U7i8O9p0AaBb'
const hook = (over: Partial<Webhook> = {}): Webhook => ({
  id: 'w1', name: 'Equipo SOC', url: 'https://hooks.example/soc', enabled: true, last_status: 200, last_error: null, last_at: '2026-12-21T09:00:00Z', created_at: '2026-12-01T00:00:00Z', ...over,
})
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })
/** Todo lo que guardan las cachés de TanStack Query, en texto, para buscar el secreto. */
const caches = (qc: QueryClient) =>
  JSON.stringify([qc.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data, q.state.error]), qc.getMutationCache().getAll().map((m) => [m.state.variables, m.state.data, m.state.error])])

afterEach(() => vi.restoreAllMocks())

describe('webhooks de aviso', () => {
  it('lista con su última entrega y nunca muestra un secreto', async () => {
    fakeServer({ 'GET /api/admin/webhooks': { body: [hook(), hook({ id: 'w2', name: 'Roto', enabled: false, last_status: 502, last_error: 'timeout', last_at: '2026-12-21T08:00:00Z' }), hook({ id: 'w3', name: 'Nuevo', last_at: null, last_status: null })] } })
    renderApp(<WebhooksPanel />)
    expect((await screen.findAllByText('https://hooks.example/soc'))[0]).toHaveClass('font-mono')
    expect(screen.getByRole('cell', { name: 'Equipo SOC' })).toBeInTheDocument()
    expect(screen.getByText(/Entregado · 200/)).toBeInTheDocument()
    expect(screen.getByText(/Falló · 502/)).toHaveClass('text-err')
    expect(screen.getByText('timeout')).toBeInTheDocument()
    expect(screen.getByText('Sin entregas')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Activar el webhook Roto' })).not.toBeChecked()
  })

  it('crear: el secreto sale una vez en un campo de solo lectura y, al cerrar, no queda en ninguna caché', async () => {
    const qc = client()
    let created = false
    const srv = fakeServer({
      'GET /api/admin/webhooks': () => ({ body: created ? [hook()] : [] }),
      'POST /api/admin/webhooks': () => ((created = true), { status: 201, body: { ...hook(), secret: SECRET } }),
    })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />, '/', qc)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    const dialog = screen.getByRole('dialog', { name: 'Añadir webhook' })
    await u.type(within(dialog).getByRole('textbox', { name: /Nombre/ }), 'Equipo SOC')
    await u.type(within(dialog).getByRole('textbox', { name: /Dirección/ }), 'https://hooks.example/soc')
    await u.click(within(dialog).getByRole('button', { name: 'Crear webhook' }))
    expect(srv.sent('POST')[0]!.body).toEqual({ name: 'Equipo SOC', url: 'https://hooks.example/soc' })
    // el secreto, una vez, en solo lectura y con aviso
    const shown = await screen.findByRole('dialog', { name: 'Webhook creado' })
    const field = within(shown).getByRole('textbox', { name: 'Secreto' })
    expect(field).toHaveValue(SECRET)
    expect(field).toHaveAttribute('readonly')
    expect(field).toHaveClass('font-mono')
    expect(within(shown).getByText(/no se volverá a mostrar/)).toBeInTheDocument()
    await u.click(within(shown).getByRole('button', { name: /Copiar/ }))
    expect(await within(shown).findByText('Secreto copiado.')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe(SECRET)
    // mientras el diálogo está abierto, la caché tampoco lo tiene
    expect(caches(qc)).not.toContain(SECRET)
    await u.click(within(shown).getByRole('button', { name: 'Ya lo he guardado' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await screen.findByText('Webhook «Equipo SOC» creado.')
    expect(caches(qc)).not.toContain(SECRET)
    expect(document.body.textContent).not.toContain(SECRET)
    // y la lista refrescada no lo trae
    expect(await screen.findByText('https://hooks.example/soc')).toBeInTheDocument()
    expect(srv.sent('GET /api/admin/webhooks').length).toBeGreaterThanOrEqual(2)
  })

  it('Escape no destruye el secreto: pregunta en línea, otra pulsación vuelve y «Cerrar sin copiarlo» lo borra', async () => {
    const qc = client()
    fakeServer({ 'GET /api/admin/webhooks': { body: [] }, 'POST /api/admin/webhooks': { status: 201, body: { ...hook(), secret: SECRET } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />, '/', qc)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    await u.type(screen.getByRole('textbox', { name: /Nombre/ }), 'A')
    await u.type(screen.getByRole('textbox', { name: /Dirección/ }), 'https://a.example/h')
    await u.click(screen.getByRole('button', { name: 'Crear webhook' }))
    const dialog = await screen.findByRole('dialog', { name: 'Webhook creado' })
    expect(screen.getByRole('textbox', { name: 'Secreto' })).toHaveFocus()
    await u.keyboard('{Escape}')
    // sigue ahí, con la pregunta y el foco en «Volver al secreto»
    expect(screen.getByRole('dialog')).toBe(dialog)
    expect(screen.getByRole('textbox', { name: 'Secreto' })).toHaveValue(SECRET)
    expect(screen.getByText('¿Ya lo has copiado?')).toBeInTheDocument()
    expect(screen.getByText(/No se volverá a mostrar/, { selector: 'p:not(.sr-only)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Volver al secreto' })).toHaveFocus()
    await u.keyboard('{Escape}')
    expect(screen.queryByText('¿Ya lo has copiado?')).toBeNull()
    expect(screen.getByRole('textbox', { name: 'Secreto' })).toHaveFocus()
    await u.keyboard('{Escape}')
    await u.click(screen.getByRole('button', { name: 'Cerrar sin copiarlo' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.body.textContent).not.toContain(SECRET)
    expect(caches(qc)).not.toContain(SECRET)
  })

  it('«Ya lo he guardado» sigue siendo la salida clara, y el detalle técnico va plegado', async () => {
    const qc = client()
    fakeServer({ 'GET /api/admin/webhooks': { body: [] }, 'POST /api/admin/webhooks': { status: 201, body: { ...hook(), secret: SECRET } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />, '/', qc)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    await u.type(screen.getByRole('textbox', { name: /Nombre/ }), 'A')
    await u.type(screen.getByRole('textbox', { name: /Dirección/ }), 'https://a.example/h')
    await u.click(screen.getByRole('button', { name: 'Crear webhook' }))
    const dialog = await screen.findByRole('dialog', { name: 'Webhook creado' })
    const details = dialog.querySelector('details')!
    expect(details).not.toHaveAttribute('open')
    expect(details.querySelector('summary')).toHaveTextContent('Detalles técnicos')
    expect(details).toHaveTextContent('X-Rastro-Signature')
    await u.click(screen.getByRole('button', { name: 'Ya lo he guardado' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(caches(qc)).not.toContain(SECRET)
  })

  it('el nombre admite como mucho 64 caracteres, el mismo tope que la API', async () => {
    fakeServer({ 'GET /api/admin/webhooks': { body: [] } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    expect(screen.getByRole('textbox', { name: /Nombre/ })).toHaveAttribute('maxlength', '64')
  })

  it('valida nombre y dirección antes de enviar y explica los errores del servidor', async () => {
    const srv = fakeServer({ 'GET /api/admin/webhooks': { body: [] }, 'POST /api/admin/webhooks': { status: 409, body: { detail: 'name_taken' } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    await u.click(screen.getByRole('button', { name: 'Crear webhook' }))
    expect(screen.getByText('Escribe un nombre.')).toBeInTheDocument()
    expect(screen.getByText('Escribe la dirección.')).toBeInTheDocument()
    await u.type(screen.getByRole('textbox', { name: /Nombre/ }), 'SOC')
    await u.type(screen.getByRole('textbox', { name: /Dirección/ }), 'ftp://x.example')
    await u.click(screen.getByRole('button', { name: 'Crear webhook' }))
    expect(screen.getByText(/Escribe una dirección http o https/)).toBeInTheDocument()
    expect(srv.sent('POST')).toHaveLength(0)
    const url = screen.getByRole('textbox', { name: /Dirección/ })
    await u.clear(url)
    await u.type(url, 'https://x.example/h')
    await u.click(screen.getByRole('button', { name: 'Crear webhook' }))
    expect(await screen.findByText('Ya hay un webhook con ese nombre.')).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Añadir webhook' })).toBeInTheDocument()
  })

  it('urlProblem: solo http(s) sin credenciales y de 2.048 caracteres como mucho', () => {
    expect(urlProblem('')).toBe('empty')
    expect(urlProblem('https://a.example/h?x=1')).toBeNull()
    expect(urlProblem('http://localhost:9000')).toBeNull()
    expect(urlProblem('https://user:pw@a.example')).toBe('invalid_url')
    expect(urlProblem('https://user@a.example')).toBe('invalid_url')
    expect(urlProblem('javascript:alert(1)')).toBe('invalid_url')
    expect(urlProblem('no es una url')).toBe('invalid_url')
    expect(urlProblem(`https://a.example/${'x'.repeat(2040)}`)).toBe('invalid_url')
  })

  it('probar enseña el resultado, también el fallo', async () => {
    let ok = true
    const srv = fakeServer({
      'GET /api/admin/webhooks': { body: [hook()] },
      'POST /api/admin/webhooks/w1/test': () => ({ body: ok ? { ok: true, status: 200, error: null } : { ok: false, status: null, error: 'conexión rechazada' } }),
    })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('button', { name: /^Probar/ }))
    expect(await screen.findByText('La prueba de «Equipo SOC» ha funcionado (respuesta 200).')).toBeInTheDocument()
    ok = false
    await u.click(screen.getByRole('button', { name: /^Probar/ }))
    expect(await screen.findByText(/ha fallado: conexión rechazada/)).toBeInTheDocument()
    expect(srv.sent('POST /api/admin/webhooks/w1/test')).toHaveLength(2)
  })

  it('rotar pide confirmación, enseña el secreto nuevo una vez y no lo deja en la caché', async () => {
    const qc = client()
    const srv = fakeServer({ 'GET /api/admin/webhooks': { body: [hook()] }, 'POST /api/admin/webhooks/w1/rotate': { body: { secret: SECRET } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />, '/', qc)
    await u.click(await screen.findByRole('button', { name: /^Rotar secreto/ }))
    const ask = screen.getByRole('dialog', { name: 'Rotar el secreto de Equipo SOC' })
    expect(srv.sent('POST')).toHaveLength(0)
    expect(ask).toHaveTextContent('dejará de valer')
    // diálogo destructivo (DESIGN_SYSTEM §7): «Cancelar» recibe el foco y rotar es el botón de peligro
    expect(within(ask).getByRole('button', { name: 'Cancelar' })).toHaveFocus()
    expect(within(ask).getByRole('button', { name: 'Rotar secreto' }).className).toContain('bg-err')
    await u.click(within(ask).getByRole('button', { name: 'Rotar secreto' }))
    const shown = await screen.findByRole('dialog', { name: 'Secreto nuevo' })
    expect(within(shown).getByRole('textbox', { name: 'Secreto' })).toHaveValue(SECRET)
    expect(caches(qc)).not.toContain(SECRET)
    await u.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: 'Secreto nuevo' })).toBeInTheDocument()
    expect(screen.getByText('¿Ya lo has copiado?')).toBeInTheDocument()
    await u.keyboard('{Escape}')
    await u.click(within(shown).getByRole('button', { name: 'Ya lo he guardado' }))
    expect(document.body.textContent).not.toContain(SECRET)
    expect(caches(qc)).not.toContain(SECRET)
  })

  it('cancelar la rotación no rota nada', async () => {
    const srv = fakeServer({ 'GET /api/admin/webhooks': { body: [hook()] } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('button', { name: /^Rotar secreto/ }))
    await u.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(srv.sent('POST')).toHaveLength(0)
  })

  it('borrar pide confirmar y nombra el webhook; activar y desactivar lo manda con PATCH', async () => {
    const srv = fakeServer({
      'GET /api/admin/webhooks': { body: [hook()] },
      'PATCH /api/admin/webhooks/w1': { body: hook({ enabled: false }) },
      'DELETE /api/admin/webhooks/w1': { status: 204 },
    })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('switch', { name: 'Activar el webhook Equipo SOC' }))
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
    expect(srv.sent('PATCH')[0]!.body).toEqual({ enabled: false })
    await u.click(screen.getByRole('button', { name: /^Borrar/ }))
    const dialog = screen.getByRole('dialog', { name: 'Borrar el webhook' })
    expect(dialog).toHaveTextContent('«Equipo SOC»')
    expect(srv.sent('DELETE')).toHaveLength(0)
    await u.click(within(dialog).getByRole('button', { name: 'Borrar' }))
    await waitFor(() => expect(srv.sent('DELETE /api/admin/webhooks/w1')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('la ventana del secreto atrapa el foco y empieza en el primer campo', async () => {
    fakeServer({ 'GET /api/admin/webhooks': { body: [] }, 'POST /api/admin/webhooks': { status: 201, body: { ...hook(), secret: SECRET } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await u.click(await screen.findByRole('button', { name: 'Añadir webhook' }))
    expect(screen.getByRole('textbox', { name: /Nombre/ })).toHaveFocus()
    await u.keyboard('SOC{Tab}https://a.example/h{Enter}')
    const shown = await screen.findByRole('dialog', { name: 'Webhook creado' })
    await u.tab()
    await u.tab()
    await u.tab()
    expect(shown.contains(document.activeElement)).toBe(true)
  })

  it('axe no encuentra fallos en la lista ni con el secreto a la vista', async () => {
    fakeServer({ 'GET /api/admin/webhooks': { body: [hook(), hook({ id: 'w2', name: 'Roto', last_error: 'x', last_status: 500 })] }, 'POST /api/admin/webhooks/w1/rotate': { body: { secret: SECRET } } })
    const u = userEvent.setup()
    renderApp(<WebhooksPanel />)
    await screen.findByRole('switch', { name: 'Activar el webhook Roto' })
    expect(await axeViolations()).toEqual([])
    await u.click(screen.getAllByRole('button', { name: /^Rotar secreto/ })[0]!)
    expect(await axeViolations()).toEqual([])
    await u.click(screen.getByRole('button', { name: 'Rotar secreto' }))
    await screen.findByRole('dialog', { name: 'Secreto nuevo' })
    expect(await axeViolations()).toEqual([])
  })
})
