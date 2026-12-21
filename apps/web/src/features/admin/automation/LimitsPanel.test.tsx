import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import type { MachineSettings } from './api'
import { LimitsPanel } from './LimitsPanel'

const settings = (over: Partial<MachineSettings> = {}): MachineSettings => ({
  triggers_enabled: true, triggers_per_graph_hour: null, schedules_enabled: true,
  env: { triggers: true, schedules: true, triggers_per_graph_hour: 200 },
  effective: { triggers: true, schedules: true, triggers_per_graph_hour: 200 },
  updated_by: null, updated_at: null, ...over,
})
afterEach(() => vi.restoreAllMocks())

describe('límites de la automatización', () => {
  it('muestra el estado efectivo y guarda los cambios con el cuerpo del contrato', async () => {
    const srv = fakeServer({
      'GET /api/admin/machines/settings': { body: settings({ updated_by: 'root', updated_at: '2026-12-20T10:00:00Z' }) },
      'PUT /api/admin/machines/settings': (c) => ({ body: settings({ ...(c.body as object), triggers_enabled: false, effective: { triggers: false, schedules: true, triggers_per_graph_hour: 50 } }) }),
    })
    const u = userEvent.setup()
    renderApp(<LimitsPanel />)
    const triggers = await screen.findByRole('switch', { name: 'Triggers activados' })
    expect(triggers).toBeChecked()
    expect(screen.getByText(/Ahora mismo los triggers están activos, las programaciones están activas y el tope es de 200 por grafo y hora\. Cambiado por root/)).toBeInTheDocument()
    await u.click(triggers)
    await u.type(screen.getByRole('textbox', { name: /Tope de entradas por grafo y hora/ }), '50')
    await u.click(screen.getByRole('button', { name: 'Guardar límites' }))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(1))
    expect(srv.sent('PUT')[0]!.body).toEqual({ triggers_enabled: false, schedules_enabled: true, triggers_per_graph_hour: 50 })
    expect(await screen.findByText('Límites guardados.')).toBeInTheDocument()
    expect(screen.getByText(/los triggers están apagados, las programaciones están activas y el tope es de 50 por grafo y hora/)).toBeInTheDocument()
  })

  it('un tope vacío se envía como null (el del servidor)', async () => {
    const srv = fakeServer({
      'GET /api/admin/machines/settings': { body: settings({ triggers_per_graph_hour: 80 }) },
      'PUT /api/admin/machines/settings': { body: settings() },
    })
    const u = userEvent.setup()
    renderApp(<LimitsPanel />)
    const field = await screen.findByRole('textbox', { name: /Tope de entradas/ })
    expect(field).toHaveValue('80')
    await u.clear(field)
    await u.click(screen.getByRole('button', { name: 'Guardar límites' }))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(1))
    expect(srv.sent('PUT')[0]!.body).toMatchObject({ triggers_per_graph_hour: null })
  })

  it.each(['0', '10001', '1.5', 'abc', '-3'])('un tope de «%s» no se envía y se explica', async (value) => {
    const srv = fakeServer({ 'GET /api/admin/machines/settings': { body: settings() }, 'PUT /api/admin/machines/settings': { body: settings() } })
    const u = userEvent.setup()
    renderApp(<LimitsPanel />)
    await u.type(await screen.findByRole('textbox', { name: /Tope de entradas/ }), value)
    await u.click(screen.getByRole('button', { name: 'Guardar límites' }))
    expect(await screen.findByText(/Escribe un entero de 1 a 10\.000/)).toBeInTheDocument()
    expect(srv.sent('PUT')).toHaveLength(0)
  })

  it('avisa si el servidor los tiene apagados por configuración', async () => {
    fakeServer({ 'GET /api/admin/machines/settings': { body: settings({ env: { triggers: false, schedules: true, triggers_per_graph_hour: 200 }, effective: { triggers: false, schedules: true, triggers_per_graph_hour: 200 } }) } })
    renderApp(<LimitsPanel />)
    expect(await screen.findByText(/La configuración del servidor lo tiene apagado/)).toBeInTheDocument()
  })

  it('un error al guardar se dice en llano y un fallo de carga deja reintentar', async () => {
    fakeServer({ 'GET /api/admin/machines/settings': { body: settings() }, 'PUT /api/admin/machines/settings': { status: 403, body: { detail: 'forbidden' } } })
    const u = userEvent.setup()
    const { unmount } = renderApp(<LimitsPanel />)
    await u.click(await screen.findByRole('button', { name: 'Guardar límites' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No tienes permiso')
    unmount()
    fakeServer({ 'GET /api/admin/machines/settings': { status: 500, body: { detail: 'x' } } })
    renderApp(<LimitsPanel />)
    expect(await screen.findByRole('button', { name: 'Reintentar' })).toBeInTheDocument()
  })

  it('axe no encuentra fallos, ni con un error de campo', async () => {
    fakeServer({ 'GET /api/admin/machines/settings': { body: settings({ env: { triggers: false, schedules: true, triggers_per_graph_hour: 200 } }) } })
    const u = userEvent.setup()
    renderApp(<LimitsPanel />)
    await screen.findByRole('switch', { name: 'Triggers activados' })
    expect(await axeViolations()).toEqual([])
    await u.type(screen.getByRole('textbox', { name: /Tope de entradas/ }), 'x')
    await u.click(screen.getByRole('button', { name: 'Guardar límites' }))
    await screen.findByText(/Escribe un entero/)
    expect(await axeViolations()).toEqual([])
  })
})
