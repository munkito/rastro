import { act, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { TFunction } from 'i18next'
import { useGraphStore } from '@/features/graph/store'
import { renderApp } from '@/test/utils'
import { fakeServer } from './fakeServer'
import { MachinePromptDialog } from './MachinePromptDialog'
import { MachineRunPanel } from './MachineRunPanel'
import { stepText } from './steps'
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
  machineDeps.place = vi.fn(async () => {})
  useMachineRuns.setState({ graphId: 'g1', me: 'u1', view: null, promptOpen: false, panelOpen: false, fitOffered: false })
  useGraphStore.setState({ readOnly: false, fitRequest: 0, viewMoved: false })
})
afterEach(() => {
  vi.useRealTimers()
  st().bind(null)
  vi.restoreAllMocks()
})

const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve() })
const finished = (produced: string[]) => ({ type: 'step_finished' as const, seq: 1, path: '0', index: 0, kind: 'run', status: 'done', outputs: produced.length, produced, note: null })
const run = (over = {}) => baseRun({ status: 'running', steps: [step()], ...over })

describe('F5-UI 1: colocar y encuadrar tras un paso', () => {
  it('coloca lo producido y encuadra el grafo', async () => {
    act(() => useMachineRuns.setState({ view: { run: run(), produced: {}, stale: false } }))
    act(() => st().event('mr1', finished(['e2', 'e3'])))
    await flush()
    expect(machineDeps.place).toHaveBeenCalledWith(['e2', 'e3'])
    expect(useGraphStore.getState().fitRequest).toBe(1)
    expect(st().fitOffered).toBe(false)
  })
  it('si el usuario movió la vista no encuadra: ofrece «Ajustar a la vista»', async () => {
    useGraphStore.setState({ viewMoved: true })
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    act(() => useMachineRuns.setState({ view: { run: run(), produced: {}, stale: false }, panelOpen: true, tab: 'machine' }))
    act(() => st().event('mr1', finished(['e2'])))
    await flush()
    expect(useGraphStore.getState().fitRequest).toBe(0)
    const btn = await screen.findByRole('button', { name: 'Ajustar a la vista' })
    await act(async () => btn.click())
    expect(useGraphStore.getState().fitRequest).toBe(1)
    expect(st().fitOffered).toBe(false)
  })
  it('un paso sin entidades nuevas no recoloca ni encuadra', async () => {
    act(() => useMachineRuns.setState({ view: { run: run(), produced: {}, stale: false } }))
    act(() => st().event('mr1', finished([])))
    await flush()
    expect(machineDeps.place).not.toHaveBeenCalled()
    expect(useGraphStore.getState().fitRequest).toBe(0)
  })
})

describe('F5-UI 3: nombre de «Seleccionar»', () => {
  const t = ((k: string, o?: { type?: string }) => (k === 'machines.kind.select_type' ? `Seleccionar ${o?.type}` : k)) as unknown as TFunction
  it('usa el nombre del tipo del filtro', () => {
    const txt = stepText(t, { select: { type: 'rastro.DNSName' } }, 'select', (x) => x, (id) => (id === 'rastro.DNSName' ? 'Nombre DNS' : id))
    expect(txt.name).toBe('Seleccionar Nombre DNS')
  })
  it('sin tipo, queda el nombre genérico', () => {
    const txt = stepText(t, { select: { where: 'x' } }, 'select', (x) => x, (id) => id)
    expect(txt.name).toBe('machines.kind.select')
  })
  it('se ve en el panel', async () => {
    fakeServer({
      'GET /api/machines/core.domain_footprint': { body: detail({ definition: { display_name: 'x', input: 'rastro.Domain', steps: [{ run: 'core.dns.domain_to_ipv4' }, { select: { type: 'rastro.DNSName' } }] } }) },
      'GET /api/catalog/entity-types': { body: { types: [{ id: 'rastro.DNSName', display_name: 'Nombre DNS', display_name_en: 'DNS name' }] } },
    })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    act(() => useMachineRuns.setState({ view: { run: run({ steps_total: 2 }), produced: {}, stale: false }, panelOpen: true, tab: 'machine' }))
    expect(await screen.findByText('Seleccionar nombres DNS')).toBeInTheDocument()
  })
})

describe('F5-UI 4 y 5: cabecera del panel', () => {
  it('«Cancelar machine» es un botón con borde y sin icono de casilla', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    act(() => useMachineRuns.setState({ view: { run: run(), produced: {}, stale: false }, panelOpen: true, tab: 'machine' }))
    const btn = await screen.findByRole('button', { name: 'Cancelar machine' })
    expect(btn.className).toContain('border-line-strong')
    expect(btn.querySelector('.lucide-square')).toBeNull()
  })
  it('el tiempo se llama «Transcurrido»', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(<MachineRunPanel onClose={() => {}} />)
    act(() => useMachineRuns.setState({ view: { run: run(), produced: {}, stale: false }, panelOpen: true, tab: 'machine' }))
    expect(await screen.findByText(/^Transcurrido: [\d:]+$/)).toBeInTheDocument()
  })
  it('el plazo de la pregunta muestra la hora y una cuenta atrás viva', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(new Date('2026-12-21T10:43:00Z'))
    const prompt = { prompt_id: 'p1', text: '¿Seguimos?', expires_at: '2026-12-21T10:45:00Z', implicit: false, reasons: [] as never[] }
    renderApp(<MachinePromptDialog />)
    act(() => useMachineRuns.setState({ view: { run: baseRun({ status: 'waiting_user', prompt }), produced: {}, stale: false }, promptOpen: true }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/Se cancelará a las .* \(en 2 min\)/)).toBeInTheDocument()
    act(() => { vi.setSystemTime(new Date('2026-12-21T10:44:00Z')); vi.advanceTimersByTime(1000) })
    expect(within(dialog).getByText(/\(en 59 s\)/)).toBeInTheDocument()
    act(() => { vi.setSystemTime(new Date('2026-12-21T10:44:40Z')); vi.advanceTimersByTime(1000) })
    expect(within(dialog).getByText(/\(en 19 s\)/)).toBeInTheDocument()
  })
})
