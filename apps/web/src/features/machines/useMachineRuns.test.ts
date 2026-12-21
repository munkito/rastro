import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { baseRun } from './testkit'
import { machineDeps, REFRESH_MS, useMachineRuns } from './useMachineRuns'

class FakeSocket {
  static last: FakeSocket | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  closed = false
  constructor(readonly url: string) {
    FakeSocket.last = this
  }
  close() {
    this.closed = true
  }
  emit(ev: unknown) {
    this.onmessage?.({ data: JSON.stringify(ev) })
  }
}

type Reply = { status?: number; body?: unknown }
function server(routes: Record<string, Reply | (() => Reply)>) {
  const calls: { url: string; method: string; body: unknown }[] = []
  const fn = vi.fn(async (url: string | URL | Request, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const u = String(url)
    calls.push({ url: u, method, body: init.body ? JSON.parse(String(init.body)) : undefined })
    const key = Object.keys(routes).find((k) => `${method} ${u}`.startsWith(k))
    const r = key ? routes[key]! : { status: 404, body: { detail: 'not_found' } }
    const { status = 200, body } = typeof r === 'function' ? r() : r
    return new Response(body === undefined ? null : JSON.stringify(body), { status })
  })
  vi.stubGlobal('fetch', fn)
  return calls
}

const refresh = vi.fn(async () => {})
const st = () => useMachineRuns.getState()

beforeEach(() => {
  vi.useFakeTimers()
  machineDeps.socket = (url) => new FakeSocket(url) as unknown as WebSocket
  machineDeps.refresh = refresh
  refresh.mockClear()
})
afterEach(() => {
  st().bind(null)
  vi.useRealTimers()
})

async function launched(run = baseRun()) {
  const calls = server({ 'GET /api/graphs/g1/machine-runs': { body: [] }, 'POST /api/graphs/g1/machine-runs': { status: 202, body: run } })
  st().bind('g1', 'u1')
  await vi.runAllTimersAsync()
  await st().launch({ machine_ref: run.machine_ref, entity_ids: ['e1'], confirm: false, disclaimers_accepted: false })
  return { calls, ws: FakeSocket.last! }
}

describe('useMachineRuns', () => {
  it('lanza, abre el panel en la pestaña Machine y el WebSocket de la ejecución', async () => {
    const { calls, ws } = await launched()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.body).toEqual({ machine_ref: 'core.domain_footprint', entity_ids: ['e1'], confirm: false, disclaimers_accepted: false })
    expect(ws.url).toMatch(/\/api\/ws\/machine-runs\/mr1$/)
    expect([st().panelOpen, st().tab, st().view?.run.id]).toEqual([true, 'machine', 'mr1'])
  })

  it('ops_hint refresca el grafo como mucho una vez por segundo', async () => {
    const { ws } = await launched()
    for (let i = 0; i < 30; i++) ws.emit({ type: 'ops_hint', graph_id: 'g1', version: i })
    expect(refresh).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(REFRESH_MS)
    expect(refresh).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(10 * REFRESH_MS)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('al terminar cierra el WebSocket, refresca y apunta la hora', async () => {
    const { ws } = await launched()
    ws.emit({ type: 'done', error: null })
    expect(ws.closed).toBe(true)
    expect(refresh).toHaveBeenCalled()
    expect(st().finishedAt).not.toBeNull()
  })

  it('la pregunta se abre sola para quien lanzó, no para otro', async () => {
    const prompt = { prompt_id: 'p1', text: '¿Seguir?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] }
    const { ws } = await launched()
    ws.emit({ type: 'prompt', prompt })
    expect(st().promptOpen).toBe(true)
    st().bind(null)
    const other = await launched(baseRun({ created_by: { id: 'u2', username: 'luis' } }))
    other.ws.emit({ type: 'prompt', prompt })
    expect(st().promptOpen).toBe(false)
    expect(st().view?.run.status).toBe('waiting_user')
  })

  it('si otra persona responde, el diálogo se cierra y lo dice', async () => {
    const prompt = { prompt_id: 'p1', text: '¿Seguir?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] }
    const { ws } = await launched()
    ws.emit({ type: 'prompt', prompt })
    ws.emit({ type: 'resumed' })
    expect([st().promptOpen, st().answeredElsewhere]).toEqual([false, true])
  })

  it('responder manda el prompt_id y la respuesta', async () => {
    const prompt = { prompt_id: 'p1', text: '¿Seguir?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] }
    const { ws } = await launched()
    ws.emit({ type: 'prompt', prompt })
    const calls = server({ 'POST /api/machine-runs/mr1/answer': { status: 202, body: baseRun({ status: 'running' }) } })
    await st().answer('continue')
    expect(calls[0]!.body).toEqual({ prompt_id: 'p1', answer: 'continue' })
    expect([st().promptOpen, st().answeredElsewhere, st().view?.run.status]).toEqual([false, false, 'running'])
  })

  it('pausar y cancelar llaman a la API y aplican el estado que devuelve', async () => {
    await launched(baseRun({ status: 'running' }))
    let calls = server({ 'POST /api/machine-runs/mr1/pause': { status: 202, body: baseRun({ status: 'running', pause_requested: true }) } })
    await st().control('pause')
    expect(calls[0]!.url).toBe('/api/machine-runs/mr1/pause')
    expect(st().view?.run.pause_requested).toBe(true)
    calls = server({ 'POST /api/machine-runs/mr1/cancel': { status: 202, body: baseRun({ status: 'cancelled' }) } })
    await st().control('cancel')
    expect(calls[0]!.url).toBe('/api/machine-runs/mr1/cancel')
    expect(st().view?.run.status).toBe('cancelled')
  })

  it('un rechazo al lanzar llega a quien lanzó y no cambia nada', async () => {
    server({ 'GET /api/graphs/g1/machine-runs': { body: [] }, 'POST /api/graphs/g1/machine-runs': { status: 409, body: { detail: 'machine_run_active', run_id: 'mr0' } } })
    st().bind('g1', 'u1')
    await expect(st().launch({ machine_ref: 'x', entity_ids: ['e1'], confirm: false, disclaimers_accepted: false })).rejects.toMatchObject({ status: 409, code: 'machine_run_active' })
    expect(st().view).toBeNull()
  })

  it('al abrir el grafo retoma una ejecución en marcha', async () => {
    server({
      'GET /api/graphs/g1/machine-runs': { body: [baseRun({ status: 'running' })] },
      'GET /api/machine-runs/mr1': { body: baseRun({ status: 'running' }) },
    })
    st().bind('g1', 'u1')
    await vi.runAllTimersAsync()
    expect(st().view?.run.status).toBe('running')
    expect(FakeSocket.last!.url).toMatch(/mr1$/)
  })

  it('al cambiar de grafo cierra el WebSocket y olvida la ejecución', async () => {
    const { ws } = await launched()
    st().bind('g2', 'u1')
    expect(ws.closed).toBe(true)
    expect(st().view).toBeNull()
  })

  it('si la conexión se corta antes del final, lo marca', async () => {
    const { ws } = await launched()
    ws.onclose?.()
    expect(st().view?.stale).toBe(true)
  })
})
