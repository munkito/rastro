import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { renderApp } from '@/test/utils'
import { axeViolations, fakeServer } from './fakeServer'
import { LaunchMachineDialog } from './LaunchMachineDialog'
import { MachinePromptDialog } from './MachinePromptDialog'
import { MachineRunPanel } from './MachineRunPanel'
import { baseRun, detail, step } from './testkit'
import { machineDeps, useMachineRuns } from './useMachineRuns'

const st = () => useMachineRuns.getState()

class FakeSocket {
  onmessage: ((m: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  close() {}
}

beforeEach(() => {
  machineDeps.socket = () => new FakeSocket() as unknown as WebSocket
  machineDeps.refresh = vi.fn(async () => {})
  useMachineRuns.setState({ graphId: 'g1', me: 'u1', view: null, launching: null, promptOpen: false, answeredElsewhere: false, undo: {}, panelOpen: false })
  useGraphStore.setState({ readOnly: false })
})
afterEach(() => {
  st().bind(null)
  vi.restoreAllMocks()
})

const withConfirm = detail({
  confirm_steps: [{ path: '0', transform: 'core.dns.domain_to_ipv4', reasons: ['api_key'] }],
})

describe('lanzar machine', () => {
  it('un 428 enseña los avisos, pide aceptarlos y relanza con disclaimers_accepted', async () => {
    let first = true
    const srv = fakeServer({
      'GET /api/machines/core.domain_footprint': { body: withConfirm },
      'POST /api/graphs/g1/machine-runs': (c) => {
        if (first) {
          first = false
          return { status: 428, body: { detail: 'disclaimer_required', disclaimers: [{ transform: 'core.dns.domain_to_ipv4', text: 'Uso bajo tu responsabilidad.' }] } }
        }
        return { status: 202, body: baseRun({ confirmed: (c.body as { confirm: boolean }).confirm }) }
      },
    })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1', 'e2']))
    const dialog = await screen.findByRole('dialog', { name: 'Lanzar machine' })
    expect(await within(dialog).findByText('Se ejecutará sobre 2 entidades.')).toBeInTheDocument()
    // la confirmación empieza sin marcar y se describe con su lista de pasos
    const confirm = within(dialog).getByRole('checkbox', { name: /Confirmo ahora/ })
    expect(confirm).not.toBeChecked()
    expect(confirm).toHaveAccessibleDescription(/gasta cuota de una clave/)
    const u = userEvent.setup()
    await u.click(confirm)
    const go = within(dialog).getByRole('button', { name: 'Lanzar machine' })
    await u.click(go)
    // 428: aparecen los avisos y no se puede lanzar sin aceptarlos
    expect(await within(dialog).findByText('Uso bajo tu responsabilidad.')).toBeInTheDocument()
    expect(go).toBeDisabled()
    expect(within(dialog).getByText('Acepta los avisos de las fuentes para lanzarla.')).toBeInTheDocument()
    await u.click(within(dialog).getByRole('checkbox', { name: 'Acepto los avisos de las fuentes' }))
    await u.click(go)
    await waitFor(() => expect(st().launching).toBeNull())
    const posts = srv.sent('POST /api/graphs/g1/machine-runs')
    expect(posts.map((p) => p.body)).toEqual([
      { machine_ref: 'core.domain_footprint', entity_ids: ['e1', 'e2'], confirm: true, disclaimers_accepted: false },
      { machine_ref: 'core.domain_footprint', entity_ids: ['e1', 'e2'], confirm: true, disclaimers_accepted: true },
    ])
    expect([st().view?.run.id, st().tab, st().panelOpen]).toEqual(['mr1', 'machine', true])
  })

  it('con otra ejecución en marcha ofrece verla', async () => {
    fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail() },
      'POST /api/graphs/g1/machine-runs': { status: 409, body: { detail: 'machine_run_active', run_id: 'mr9' } },
      'GET /api/machine-runs/mr9': { body: baseRun({ id: 'mr9', status: 'running' }) },
    })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Lanzar machine' }))
    expect(await screen.findByText(/Ya tienes una machine en marcha/)).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'Ver la ejecución en marcha' }))
    await waitFor(() => expect(st().view?.run.id).toBe('mr9'))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('manda la huella revisada y, si la machine cambió, lo dice y recarga el detalle', async () => {
    let gets = 0
    const srv = fakeServer({
      'GET /api/machines/core.domain_footprint': () => {
        gets += 1
        return { body: detail({ ...withConfirm, definition_sha256: gets === 1 ? 'a'.repeat(64) : 'b'.repeat(64) }) }
      },
      'POST /api/graphs/g1/machine-runs': { status: 409, body: { detail: 'machine_changed', definition_sha256: 'b'.repeat(64) } },
    })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const u = userEvent.setup()
    const dialog = await screen.findByRole('dialog', { name: 'Lanzar machine' })
    await u.click(await within(dialog).findByRole('checkbox', { name: /Confirmo ahora/ }))
    await u.click(within(dialog).getByRole('button', { name: 'Lanzar machine' }))
    expect(await within(dialog).findByText(/La machine ha cambiado mientras la revisabas/)).toBeInTheDocument()
    expect(srv.sent('POST /api/graphs/g1/machine-runs')[0]?.body).toMatchObject({ confirm: true, definition_sha256: 'a'.repeat(64) })
    // la confirmación no se arrastra a la versión nueva
    await waitFor(() => expect(gets).toBe(2))
    expect(within(dialog).getByRole('checkbox', { name: /Confirmo ahora/ })).not.toBeChecked()
  })

  it('el 409 machine_changed es un aviso (status), no un error (alert)', async () => {
    fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail({ ...withConfirm, definition_sha256: 'a'.repeat(64) }) },
      'POST /api/graphs/g1/machine-runs': { status: 409, body: { detail: 'machine_changed', definition_sha256: 'b'.repeat(64) } },
    })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const u = userEvent.setup()
    const dialog = await screen.findByRole('dialog', { name: 'Lanzar machine' })
    await u.click(await within(dialog).findByRole('checkbox', { name: /Confirmo ahora/ }))
    await u.click(within(dialog).getByRole('button', { name: 'Lanzar machine' }))
    const note = (await within(dialog).findByText(/La machine ha cambiado mientras la revisabas/)).closest('[role]')
    expect(note).toHaveAttribute('role', 'status')
  })

  it('si la recarga tras el 409 falla, el formulario y su aviso siguen a la vista', async () => {
    let gets = 0
    fakeServer({
      'GET /api/machines/core.domain_footprint': () => {
        gets += 1
        return gets === 1 ? { body: detail({ ...withConfirm, definition_sha256: 'a'.repeat(64) }) } : { status: 500, body: { detail: 'boom' } }
      },
      'POST /api/graphs/g1/machine-runs': { status: 409, body: { detail: 'machine_changed', definition_sha256: 'b'.repeat(64) } },
    })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const u = userEvent.setup()
    const dialog = await screen.findByRole('dialog', { name: 'Lanzar machine' })
    await u.click(await within(dialog).findByRole('checkbox', { name: /Confirmo ahora/ }))
    await u.click(within(dialog).getByRole('button', { name: 'Lanzar machine' }))
    await waitFor(() => expect(gets).toBeGreaterThanOrEqual(2))
    expect(await within(dialog).findByText(/La machine ha cambiado mientras la revisabas/)).toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: /Confirmo ahora/ })).toBeInTheDocument()
  })

  it('axe no encuentra fallos en el diálogo', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail({ ...withConfirm, disclaimers: [{ transform: 'x.y', text: 'Aviso', accepted: false }] }) } })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    await screen.findByText('Aviso')
    expect(await axeViolations()).toEqual([])
  })
})

function showRun(run = baseRun({ status: 'running', steps: [step({ status: 'done' }), step({ seq: 2, index: 1, path: '1', kind: 'filter', status: 'running', outputs: null })] })) {
  act(() => useMachineRuns.setState({ view: { run, produced: { 0: ['e2', 'e3'] }, stale: false }, panelOpen: true, tab: 'machine' }))
}

describe('panel de ejecución', () => {
  it('pausa, reanuda y cancela con confirmación en línea', async () => {
    const srv = fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail() },
      'POST /api/machine-runs/mr1/pause': { body: baseRun({ status: 'paused' }) },
      'POST /api/machine-runs/mr1/resume': { body: baseRun({ status: 'running' }) },
      'POST /api/machine-runs/mr1/cancel': { body: baseRun({ status: 'cancelled', finished_at: '2026-12-21T10:01:00Z' }) },
    })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    showRun()
    const panel = await screen.findByRole('region', { name: 'Huella de dominio' })
    expect(within(panel).getByText('Paso 1 de 3')).toBeInTheDocument()
    const steps = within(panel).getByRole('list', { name: 'Pasos de la machine' })
    expect(within(steps).getAllByRole('listitem')).toHaveLength(3)
    expect(within(steps).getByText('1 entradas → 2 resultados')).toBeInTheDocument()
    const u = userEvent.setup()
    await u.click(within(panel).getByRole('button', { name: 'Pausar' }))
    expect(await within(panel).findByText('En pausa')).toBeInTheDocument()
    await u.click(within(panel).getByRole('button', { name: 'Reanudar' }))
    expect(await within(panel).findByRole('button', { name: 'Pausar' })).toBeInTheDocument()
    await u.click(within(panel).getByRole('button', { name: 'Cancelar machine' }))
    expect(within(panel).getByRole('alert')).toHaveTextContent('¿Cancelar la machine?')
    expect(srv.sent('POST /api/machine-runs/mr1/cancel')).toHaveLength(0)
    await u.click(within(panel).getByRole('button', { name: 'Sí, cancelar' }))
    expect(await within(panel).findByText('Cancelada')).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: /Pausar|Cancelar machine/ })).toBeNull()
    expect(within(steps).getAllByText('Saltado por cancelación').length).toBeGreaterThan(0)
  })

  it('el estado se anuncia en una región viva y el error del run sale en texto', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    showRun(baseRun({ status: 'error', finished_at: '2026-12-21T10:01:00Z', error: { code: 'max_jobs', message: 'x' } }))
    expect(await screen.findByText('Machine Huella de dominio: Con error')).toHaveAttribute('aria-live', 'polite')
    expect(screen.getByRole('alert')).toBeInTheDocument()
  })

  it('props_too_large sale en llano', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    showRun(baseRun({ status: 'error', finished_at: '2026-12-21T10:01:00Z', error: { code: 'props_too_large', message: 'raw' } }))
    expect(await screen.findByText(/leer demasiados datos de las entidades/)).toBeInTheDocument()
  })

  it('«Deshacer el borrado» usa la entrada de deshacer del motor', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    const engine = { undoDepth: 4, undo: vi.fn(async () => {}), submit: vi.fn() }
    useGraphStore.setState({ engine: engine as never })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    showRun(baseRun({ status: 'running', steps: [step({ seq: 7, kind: 'delete_unselected' })] }))
    act(() => useMachineRuns.setState({ undo: { 7: { inverse: [], count: 3, depth: 4, used: false } } }))
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Deshacer el borrado (3 entidades)' }))
    expect(engine.undo).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Borrado deshecho' })).toBeDisabled()
    useGraphStore.setState({ engine: null })
  })

  it('axe no encuentra fallos en el panel', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    showRun()
    await screen.findByText('Paso 1 de 3')
    expect(await axeViolations()).toEqual([])
  })
})

describe('pregunta de la machine', () => {
  const waiting = () =>
    baseRun({
      status: 'waiting_user',
      step_index: 2,
      prompt: { prompt_id: 'p1', text: '¿Seguimos con los puertos?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] },
    })

  it('se maneja con teclado: el foco empieza en «Continuar» y Enter responde', async () => {
    const srv = fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail() },
      'POST /api/machine-runs/mr1/answer': { body: baseRun({ status: 'running', step_index: 2 }) },
    })
    renderApp(<MachinePromptDialog />)
    act(() => useMachineRuns.setState({ view: { run: waiting(), produced: {}, stale: false }, promptOpen: true }))
    const dialog = await screen.findByRole('dialog', { name: 'La machine espera tu respuesta' })
    expect(within(dialog).getByText('¿Seguimos con los puertos?')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Continuar' })).toHaveFocus()
    await userEvent.setup().keyboard('{Enter}')
    await waitFor(() => expect(srv.sent('POST /api/machine-runs/mr1/answer')).toHaveLength(1))
    expect(srv.sent('POST /api/machine-runs/mr1/answer')[0]!.body).toEqual({ prompt_id: 'p1', answer: 'continue' })
  })

  it('F15: el paso siguiente sale de la definición congelada de la ejecución, no de la machine editable', async () => {
    // la machine editable ya dice otra cosa (gratuita) que lo congelado (paso 3 con transform de pago)
    const srv = fakeServer({
      'GET /api/machines/core.domain_footprint': {
        body: detail({ definition: { display_name: 'x', input: 'rastro.Domain', steps: [{ run: 'core.dns.domain_to_ipv4' }, { run: 'core.dns.domain_to_ipv4' }, { run: 'core.dns.domain_to_ipv4' }, { run: 'core.dns.domain_to_ipv4', name: 'Resolver DNS (gratuito)' }] } as never }),
      },
    })
    const run = waiting()
    run.prompt = { ...run.prompt!, next_step: { index: 3, step: { run: 'core.dns.domain_to_ipv4', name: 'Paso congelado de pago' } } }
    renderApp(<MachinePromptDialog />)
    act(() => useMachineRuns.setState({ view: { run, produced: {}, stale: false }, promptOpen: true }))
    const dialog = await screen.findByRole('dialog', { name: 'La machine espera tu respuesta' })
    expect(within(dialog).getByText('Paso congelado de pago')).toBeInTheDocument()
    expect(within(dialog).queryByText('Resolver DNS (gratuito)')).toBeNull()
    expect(srv.sent('GET /api/machines/core.domain_footprint')).toHaveLength(0)
  })

  it('Escape cierra sin responder; Tab llega a «Detener la machine»', async () => {
    const srv = fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachinePromptDialog />)
    act(() => useMachineRuns.setState({ view: { run: waiting(), produced: {}, stale: false }, promptOpen: true }))
    await screen.findByRole('dialog')
    const u = userEvent.setup()
    await u.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Detener la machine' })).toHaveFocus()
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(st().promptOpen).toBe(false)
    expect(srv.sent('POST /api/machine-runs/mr1/answer')).toHaveLength(0)
  })

  it('si ya respondió otra persona lo dice', async () => {
    fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail() },
      'POST /api/machine-runs/mr1/answer': { status: 409, body: { detail: 'prompt_mismatch' } },
    })
    renderApp(<MachinePromptDialog />)
    act(() => useMachineRuns.setState({ view: { run: waiting(), produced: {}, stale: false }, promptOpen: true }))
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Continuar' }))
    expect(await screen.findByText('Ya respondió otra persona o el plazo terminó.')).toBeInTheDocument()
  })
})
