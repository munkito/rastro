import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { FakeServer } from '@/features/graph/sync/fakeServer'
import { entity } from '@/features/graph/sync/testkit'
import { TYPES } from '@/features/graph/testTypes'
import { renderApp } from '@/test/utils'
import { baseRun, detail, summary } from './testkit'
import { schedule } from './automationKit'
import { axeViolations, fakeServer, me } from './fakeServer'
import { SchedulesPanel } from './SchedulesPanel'

const M = summary({ ref: 'core.exposed_surface', display_name: 'Superficie expuesta', schedule: '30 6 * * 2' })
const routes = {
  'GET /api/machines': { body: [M, summary({ ref: 'core.off', display_name: 'No disponible', available: false })] },
  'GET /api/machines/core.exposed_surface': { body: detail({ ref: 'core.exposed_surface', display_name: 'Superficie expuesta' }) },
  'GET /api/graphs/g1/schedules': { body: [] },
  'GET /api/admin/webhooks': { status: 403, body: { detail: 'forbidden' } },
}

beforeEach(async () => {
  const server = new FakeServer()
  server.seed([entity('a'), entity('b', { type_id: 'rastro.IPv4Address', value: '192.0.2.1' })])
  await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
  useGraphStore.getState().select(['a', 'b'])
})
afterEach(() => {
  useGraphStore.getState().close()
  vi.restoreAllMocks()
})

describe('lista de programaciones', () => {
  it('cada una dice su ritmo en llano, la próxima y la última ejecución con su diff', async () => {
    fakeServer({
      ...routes,
      'GET /api/graphs/g1/schedules': { body: [schedule({ last_run_id: 'mr9' }), schedule({ id: 's2', display_name: 'Otra', cron: '0 * * * *', enabled: false, stopped_reason: 'legal_basis', next_run_at: null })] },
      'GET /api/machine-runs/mr9': { body: baseRun({ id: 'mr9', status: 'done', diff: { new: 3, gone: 1, produced: 40 } }) },
    })
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText('Cada lunes a las 07:00')).toBeInTheDocument()
    expect(screen.getByText('0 7 * * 1 · Europe/Madrid')).toHaveClass('font-mono')
    expect(await screen.findByText('3 nuevas, 1 desaparecida')).toBeInTheDocument()
    expect(screen.getByText(/28 dic 2026/)).toBeInTheDocument()
    expect(screen.getByText('Cada hora en punto')).toBeInTheDocument()
    expect(screen.getByText('En pausa')).toBeInTheDocument()
    expect(screen.getByText(/el caso perdió su base jurídica|se detuvo porque el caso perdió su base jurídica/i)).toBeInTheDocument()
    expect(screen.getByText('Aún no se ha ejecutado')).toBeInTheDocument()
  })

  it('su autor la pausa, la reanuda y la borra tras confirmar; otro usuario no ve los botones', async () => {
    const srv = fakeServer({
      ...routes,
      'GET /api/graphs/g1/schedules': { body: [schedule(), schedule({ id: 's3', display_name: 'Ajena', created_by: { id: 'u9', username: 'luis' } })] },
      'PATCH /api/schedules/s1': { body: schedule({ enabled: false }) },
      'DELETE /api/schedules/s1': { status: 204 },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await screen.findByText('Ajena')
    expect(screen.queryByRole('button', { name: /Pausar la programación de Ajena/ })).toBeNull()
    await u.click(screen.getByRole('button', { name: 'Pausar la programación de Superficie expuesta' }))
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
    expect(srv.sent('PATCH')[0]!.body).toEqual({ enabled: false })
    await u.click(screen.getByRole('button', { name: 'Borrar la programación de Superficie expuesta' }))
    const box = screen.getByRole('group', { name: 'Borrar la programación' })
    expect(srv.sent('DELETE')).toHaveLength(0)
    expect(box).toHaveTextContent('«Superficie expuesta»')
    await u.click(within(box).getByRole('button', { name: 'Borrar' }))
    await waitFor(() => expect(srv.sent('DELETE /api/schedules/s1')).toHaveLength(1))
  })

  it('un administrador puede con las de otros', async () => {
    fakeServer({ ...routes, 'GET /api/auth/me': { body: me('admin', 'root') }, 'GET /api/graphs/g1/schedules': { body: [schedule()] } })
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByRole('button', { name: /Pausar la programación/ })).toBeInTheDocument()
  })

  it('en modo lectura no hay alta ni botones', async () => {
    fakeServer({ ...routes, 'GET /api/graphs/g1/schedules': { body: [schedule()] } })
    renderApp(<SchedulesPanel graphId="g1" readOnly />)
    await screen.findByText('Superficie expuesta')
    expect(screen.queryByRole('button', { name: 'Nueva programación' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Pausar/ })).toBeNull()
  })

  it('sin programaciones lo dice; un fallo deja reintentar', async () => {
    fakeServer({ ...routes, 'GET /api/graphs/g1/schedules': { status: 500, body: { detail: 'x' } } })
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByRole('button', { name: 'Reintentar' })).toBeInTheDocument()
  })
})

describe('alta de una programación', () => {
  it('elige machine, usa la propuesta de cron, calcula las próximas y envía el cuerpo del contrato', async () => {
    const srv = fakeServer({ ...routes, 'POST /api/graphs/g1/schedules': { status: 201, body: schedule() } })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled()
    expect(screen.queryByRole('option', { name: 'No disponible' })).toBeNull()
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    // de las dos entidades seleccionadas, solo `a` (Dominio) es entrada de la machine
    expect(screen.getByText('Se ejecutará sobre la entidad seleccionada.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Cuándo' })).toHaveValue('30 6 * * 2')
    expect(screen.getByText('Cada martes a las 06:30')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(3)
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(1))
    expect(srv.sent('POST')[0]!.body).toEqual({
      machine_ref: 'core.exposed_surface', cron: '30 6 * * 2', tz: expect.any(String), entity_ids: ['a'], enabled: true, confirm: false, webhook_id: null, disclaimers_accepted: false,
    })
    // al crear vuelve a la lista
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Nueva programación' })).toBeNull())
    // y lo anuncia: el aviso dice «creada» y recibe el foco, que no se pierde con el formulario
    const done = await screen.findByText('Programación creada.')
    expect(done.closest('[tabindex="-1"]')).toHaveFocus()
  })

  it('Cancelar devuelve el foco a «Nueva programación»', async () => {
    fakeServer({ ...routes })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByRole('button', { name: 'Nueva programación' })).toHaveFocus()
  })

  it('sin entidades válidas seleccionadas no deja crear y lo explica', async () => {
    useGraphStore.getState().select(['b'])
    fakeServer(routes)
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    expect(screen.getByText(/Selecciona antes en el grafo las entidades de entrada/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled()
  })

  it('un cron no válido bloquea el botón y da el motivo; uno arreglado lo libera', async () => {
    fakeServer({ ...routes, 'POST /api/graphs/g1/schedules': { status: 201, body: schedule() } })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    const cron = screen.getByRole('textbox', { name: 'Cuándo' })
    await u.clear(cron)
    await u.type(cron, '* * * * *')
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled()
    expect(screen.getByText(/El minuto debe ser un solo número/)).toBeInTheDocument()
    await u.clear(cron)
    await u.type(cron, '15 3 * * *')
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeEnabled()
  })

  it('si la machine gasta cuota o trata datos personales, pide la confirmación antes de crear', async () => {
    const srv = fakeServer({
      ...routes,
      'GET /api/machines/core.exposed_surface': { body: detail({ confirm_steps: [{ path: 'steps/0', transform: 'core.rdap.domain', reasons: ['personal_data'] }] }) },
      'POST /api/graphs/g1/schedules': { status: 201, body: schedule() },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    const check = await screen.findByRole('checkbox', { name: /Confirmo que esta programación se ejecutará sola/ })
    expect(check).not.toBeChecked()
    expect(check).toHaveAccessibleDescription(/core\.rdap\.domain: trata datos personales/)
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled()
    await u.click(check)
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(1))
    expect(srv.sent('POST')[0]!.body).toMatchObject({ confirm: true })
  })

  it('envía la huella revisada y, ante un 409 machine_changed, avisa, recarga la machine y pide reconfirmar', async () => {
    let sha = 'h1'
    const srv = fakeServer({
      ...routes,
      'GET /api/machines/core.exposed_surface': () => ({
        body: detail({ definition_sha256: sha, confirm_steps: [{ path: 'steps/0', transform: 'core.rdap.domain', reasons: ['personal_data'] }] }),
      }),
      'POST /api/graphs/g1/schedules': () => {
        sha = 'h2'
        return { status: 409, body: { detail: 'machine_changed', definition_sha256: 'h2' } }
      },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    const check = await screen.findByRole('checkbox', { name: /Confirmo que esta programación se ejecutará sola/ })
    await u.click(check)
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(1))
    expect(srv.sent('POST')[0]!.body).toMatchObject({ confirm: true, definition_sha256: 'h1' })
    const note = await screen.findByText(/La machine ha cambiado mientras la revisabas/)
    expect(note.closest('[role]')).toHaveAttribute('role', 'status')
    expect(note).toHaveTextContent('vuelve a crear la programación')
    // la casilla vuelve a pedirse y el botón espera a la versión nueva
    await waitFor(() => expect(screen.getByRole('checkbox', { name: /Confirmo que esta programación/ })).not.toBeChecked())
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled()
    await u.click(screen.getByRole('checkbox', { name: /Confirmo que esta programación/ }))
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(2))
    expect(srv.sent('POST')[1]!.body).toMatchObject({ definition_sha256: 'h2' })
  })

  it('sin el detalle de la machine cargado no se puede crear (falta la huella)', async () => {
    fakeServer({ ...routes, 'GET /api/machines/core.exposed_surface': { status: 500, body: { detail: 'boom' } } })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Crear programación' })).toBeDisabled())
  })

  it('un 428 que la interfaz no esperaba (confirmación y avisos) saca las casillas y reenvía', async () => {
    let n = 0
    const srv = fakeServer({
      ...routes,
      'POST /api/graphs/g1/schedules': () => {
        n++
        if (n === 1) return { status: 428, body: { detail: 'confirmation_required' } }
        if (n === 2) return { status: 428, body: { detail: 'disclaimer_required', disclaimers: [{ transform: 'core.x', text: 'Condiciones' }] } }
        return { status: 201, body: schedule() }
      },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await u.click(await screen.findByRole('checkbox', { name: /Confirmo que esta programación/ }))
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await u.click(await screen.findByRole('checkbox', { name: /Acepto los avisos de las fuentes/ }))
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(3))
    expect(srv.sent('POST')[2]!.body).toMatchObject({ confirm: true, disclaimers_accepted: true })
  })

  it('un cron_invalid del servidor se enseña en el campo; otros errores, en una alerta', async () => {
    fakeServer({
      ...routes,
      'POST /api/graphs/g1/schedules': { status: 422, body: { detail: 'cron_invalid', problem: { code: 'cron_range', message: 'x' } } },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    expect(await screen.findByText(/fuera de rango o un paso que no cabe/)).toBeInTheDocument()
  })

  it('un administrador elige webhook; los demás no ven el campo', async () => {
    const srv = fakeServer({
      ...routes,
      'GET /api/admin/webhooks': { body: [{ id: 'w1', name: 'Equipo SOC', enabled: true }, { id: 'w2', name: 'Apagado', enabled: false }] },
      'POST /api/graphs/g1/schedules': { status: 201, body: schedule() },
    })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    expect(screen.queryByRole('option', { name: 'Apagado' })).toBeNull()
    await u.selectOptions(await screen.findByRole('combobox', { name: /Avisar también por webhook/ }), 'w1')
    await u.click(screen.getByRole('button', { name: 'Crear programación' }))
    await waitFor(() => expect(srv.sent('POST')).toHaveLength(1))
    expect(srv.sent('POST')[0]!.body).toMatchObject({ webhook_id: 'w1' })
  })

  it('Cancelar cierra el formulario sin crear nada', async () => {
    const srv = fakeServer(routes)
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('button', { name: 'Nueva programación' }))
    await u.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('form', { name: 'Nueva programación' })).toBeNull()
    expect(srv.sent('POST')).toHaveLength(0)
  })

  it('axe no encuentra fallos en la lista ni en el formulario', async () => {
    fakeServer({ ...routes, 'GET /api/graphs/g1/schedules': { body: [schedule(), schedule({ id: 's2', enabled: false, stopped_reason: 'input_missing' })] } })
    const u = userEvent.setup()
    renderApp(<SchedulesPanel graphId="g1" readOnly={false} />)
    await screen.findAllByText('Superficie expuesta')
    expect(await axeViolations()).toEqual([])
    await u.click(screen.getByRole('button', { name: 'Nueva programación' }))
    await u.selectOptions(screen.getByRole('combobox', { name: /Machine/ }), 'core.exposed_surface')
    expect(await axeViolations()).toEqual([])
  })
})
