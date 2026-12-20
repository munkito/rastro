import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { RunInfo, TransformInfo } from './api'
import { MAX_RUNS, sockets, trim, useRuns } from './runs'
import { fromRun } from './runView'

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

const info: TransformInfo = {
  id: 'core.dns.domain_to_ipv4', version: '1.0.0', display_name: 'A Direcciones IPv4', description: '', set: 'core.dns',
  source: 'DNS', inputs: ['rastro.DNSName'], outputs: ['rastro.IPv4Address'], settings: {}, personal_data: false, active: false,
  disclaimer: null, disclaimer_accepted: false, requires_api_key: null, applies_to: ['rastro.Domain'],
  quota: { daily: null, monthly: null, used: { day: 0, month: 0 } },
}
const run: RunInfo = {
  id: 'r1', graph_id: 'g1', transform_id: info.id, transform_version: '1.0.0', status: 'queued', limit: 12, total: 1,
  finished: 0, failed: 0, created_at: null, jobs: [{ id: 'j1', input_entity_id: 'e1', status: 'queued', cached: false, results: 0, error: null }],
}

describe('ejecuciones', () => {
  beforeEach(() => {
    sockets.make = (url) => new FakeSocket(url) as unknown as WebSocket
    useRuns.getState().bind('g1')
  })
  afterEach(() => {
    vi.restoreAllMocks()
    useRuns.getState().bind(null)
  })

  it('lanza, abre el WebSocket, sigue los eventos y lo cierra al final', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(run), { status: 202 }))
    await useRuns.getState().run(info, ['e1'], 50)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/graphs/g1/runs')
    expect(JSON.parse(String(init!.body))).toEqual({ transform_id: info.id, entity_ids: ['e1'], limit: 50 })
    const ws = FakeSocket.last!
    expect(ws.url).toMatch(/\/api\/ws\/runs\/r1$/)
    expect(useRuns.getState().panelOpen).toBe(true)
    ws.emit({ type: 'job', job_id: 'j1', status: 'done', results: 2, cached: true })
    ws.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    const v = useRuns.getState().runs[0]!
    expect([v.status, v.results, v.cached]).toEqual(['done', 2, 1])
    expect(ws.closed).toBe(true)
  })

  it('si la conexión se corta antes del final, lo marca', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(run), { status: 202 }))
    await useRuns.getState().run(info, ['e1'], 12, true)
    FakeSocket.last!.onclose?.()
    expect(useRuns.getState().runs[0]!.stale).toBe(true)
  })

  it('un rechazo de la API llega a quien lanzó (p. ej. disclaimer)', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'disclaimer_required', info: 'Texto' }), { status: 428 }),
    )
    await expect(useRuns.getState().run(info, ['e1'], 12)).rejects.toMatchObject({ status: 428, code: 'disclaimer_required' })
    expect(useRuns.getState().runs).toHaveLength(0)
  })

  it('recorta las terminadas más antiguas, nunca las en curso', () => {
    const views = Array.from({ length: MAX_RUNS + 3 }, (_, i) => ({
      ...fromRun({ ...run, id: `r${i}`, status: i === MAX_RUNS + 2 ? 'running' : 'done' }, 'x'),
    }))
    const out = trim(views)
    expect(out).toHaveLength(MAX_RUNS)
    expect(out.at(-1)!.id).toBe(`r${MAX_RUNS + 2}`)
  })
})
