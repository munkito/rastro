import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { renderApp } from '@/test/utils'
import { schedule, transform, trigger } from './automationKit'
import { axeViolations, fakeServer } from './fakeServer'
import { LaunchMachineDialog } from './LaunchMachineDialog'
import { MachinePromptDialog } from './MachinePromptDialog'
import { MachineRunPanel } from './MachineRunPanel'
import { ScheduleRow } from './ScheduleRow'
import { baseRun, detail, step } from './testkit'
import { TriggersPanel } from './TriggersPanel'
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

describe('foco en la ejecución de una machine', () => {
  it('«Cancelar machine» manda el foco a la confirmación y «No» lo devuelve al botón', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    act(() => useMachineRuns.setState({ view: { run: baseRun({ status: 'running', steps: [step()] }), produced: { 0: ['e2'] }, stale: false }, panelOpen: true, tab: 'machine' }))
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Cancelar machine' }))
    expect(screen.getByRole('alert')).toHaveFocus()
    await u.click(screen.getByRole('button', { name: 'No' }))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancelar machine' })).toHaveFocus()
  })

  it('el paso enfocable tiene nombre accesible con su número y su estado, y «Responder» es primario', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    const run = baseRun({ status: 'waiting_user', step_index: 2, steps: [step({ status: 'done' }), step({ seq: 3, index: 2, path: '2', kind: 'prompt', status: 'waiting', outputs: null })] })
    act(() => useMachineRuns.setState({ view: { run, produced: { 0: ['e2'] }, stale: false }, panelOpen: true, tab: 'machine' }))
    const row = await screen.findByRole('listitem', { name: /^Paso 1: .*Hecho\. Al enfocarlo se resaltan en el grafo/ })
    expect(row).toHaveAttribute('tabindex', '0')
    const answer = screen.getByRole('button', { name: 'Responder' })
    expect(answer.className).toContain('bg-accent')
    // el texto de «caché» ya no cambia de fondo al enfocar (--warn sobre --panel-2 no llega a 4.5:1)
    expect(row.className).not.toContain('focus-visible:bg-panel-2')
    expect(await axeViolations()).toEqual([])
  })
})

describe('foco en los diálogos de machines', () => {
  it('mientras carga, el foco está en el diálogo; al llegar el formulario pasa a su primer control', async () => {
    let release: (v: unknown) => void = () => {}
    const gate = new Promise((r) => (release = r))
    fakeServer({ 'GET /api/machines/core.domain_footprint': async () => (await gate, { body: detail({ confirm_steps: [{ path: '0', transform: 'core.dns.domain_to_ipv4', reasons: ['api_key'] }] }) }) })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const dialog = await screen.findByRole('dialog', { name: 'Lanzar machine' })
    expect(await within(dialog).findByRole('status')).toBeInTheDocument()
    expect(dialog).toHaveFocus()
    release(null)
    const confirm = await within(dialog).findByRole('checkbox', { name: /Confirmo ahora/ })
    await waitFor(() => expect(confirm).toHaveFocus())
  })

  it('sin controles previos, al llegar el formulario el foco cae en «Cancelar»', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<LaunchMachineDialog />)
    act(() => st().openLaunch('core.domain_footprint', ['e1']))
    const cancel = await screen.findByRole('button', { name: 'Cancelar' })
    await waitFor(() => expect(cancel).toHaveFocus())
  })

  it('la pregunta de la machine devuelve el foco al botón pulsado si la respuesta falla', async () => {
    fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail() },
      'POST /api/machine-runs/mr1/answer': { status: 500, body: { detail: 'x' } },
    })
    renderApp(<MachinePromptDialog />)
    const waiting = baseRun({ status: 'waiting_user', step_index: 2, prompt: { prompt_id: 'p1', text: '¿Seguimos?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] } })
    act(() => useMachineRuns.setState({ view: { run: waiting, produced: {}, stale: false }, promptOpen: true }))
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Detener la machine' }))
    await screen.findByRole('alert')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Detener la machine' })).toHaveFocus())
  })
})

describe('foco y avisos en triggers y programaciones', () => {
  const KEYED = transform({ id: 'core.dns.a', display_name: 'A Direcciones IPv4' })
  const withTrigger = trigger({ triggers: [{ when: "entity.type == 'rastro.Domain'", run: 'core.dns.a', limit: 12 }] })

  it('los avisos de las fuentes reciben el foco al aparecer y el interruptor lo recupera al cancelar', async () => {
    fakeServer({
      'GET /api/transforms': { body: [KEYED] },
      'GET /api/machines': { body: [] },
      'GET /api/machines/core.watch_domains': { body: detail({ definition_sha256: 'c'.repeat(64) }) },
      'GET /api/graphs/g1/triggers': { body: [withTrigger] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { status: 428, body: { detail: 'disclaimer_required', disclaimers: [{ transform: 'core.dns.a', text: 'Condiciones' }] } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    const sw = await screen.findByRole('switch')
    await u.click(sw)
    const box = await screen.findByRole('group', { name: 'Acepta los avisos de las fuentes' })
    await waitFor(() => expect(box).toHaveFocus())
    await u.click(within(box).getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('group', { name: 'Acepta los avisos de las fuentes' })).toBeNull()
    expect(screen.getByRole('switch')).toHaveFocus()
  })

  it('una razón de desactivación que no conocemos no enseña la clave cruda', async () => {
    fakeServer({
      'GET /api/transforms': { body: [KEYED] },
      'GET /api/machines': { body: [] },
      'GET /api/graphs/g1/triggers': { body: [trigger({ disabled_reason: 'cron_invalid' as never }), trigger({ machine_ref: 'x.y', display_name: 'Otra', disabled_reason: 'inventada' as never })] },
    })
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText(/por un error en su configuración/)).toBeInTheDocument()
    expect(screen.getByText(/por un motivo que no conozco/)).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/automation\.triggers\.stopped/)
  })

  it('pausar bloquea el botón mientras se envía: un doble clic manda una sola petición', async () => {
    // La respuesta espera a que la prueba la suelte: con un retardo fijo (50 ms), en una máquina cargada llegaba
    // antes de comprobar el botón y la prueba fallaba sin que el componente hiciera nada mal (23/12/2026).
    let n = 0
    let release: () => void = () => {}
    const held = new Promise<void>((r) => (release = r))
    const srv = fakeServer({
      'GET /api/machine-runs/x': { body: baseRun() },
      'PATCH /api/schedules/s1': async () => (n++, await held, { body: schedule({ enabled: false }) }),
    })
    renderApp(<ul><ScheduleRow s={schedule()} canEdit /></ul>)
    const btn = screen.getByRole('button', { name: 'Pausar la programación de Superficie expuesta' })
    await userEvent.setup().dblClick(btn)
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
    expect(n).toBe(1)
    expect(btn).toBeDisabled()
    expect(btn).toHaveAttribute('aria-busy', 'true')
    release()
    await waitFor(() => expect(btn).not.toHaveAttribute('aria-busy', 'true'))
    expect(n).toBe(1)
  })

  it('una programación detenida por motivos nuevos dice qué hacer', async () => {
    renderApp(
      <ul>
        <ScheduleRow s={schedule({ enabled: false, next_run_at: null, stopped_reason: 'disclaimer_required' as never })} canEdit />
        <ScheduleRow s={schedule({ id: 's2', enabled: false, next_run_at: null, stopped_reason: 'cron_invalid' as never })} canEdit />
        <ScheduleRow s={schedule({ id: 's3', enabled: false, next_run_at: null, stopped_reason: 'otra' as never })} canEdit />
      </ul>,
    )
    expect(await screen.findByText(/falta aceptar los avisos de las fuentes/)).toBeInTheDocument()
    expect(screen.getByText(/su horario ya no es válido/)).toBeInTheDocument()
    expect(screen.getByText(/por un motivo que no conozco/)).toBeInTheDocument()
  })
})
