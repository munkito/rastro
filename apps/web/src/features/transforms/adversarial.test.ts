// Pruebas adversariales del cliente de transforms (F2-03, F2-04, F2-05), escritas contra el contrato
// (docs/REQUIREMENTS.md, docs/api/F2.md, docs/DESIGN_SYSTEM.md §14), sin ver la implementación.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { RunEvent, RunInfo, TransformInfo } from './api'
import { MAX_RUNS, sockets, useRuns } from './runs'
import { MAX_LOG_LINES, applyEvent, fromRun, isFinal } from './runView'

const mkRun = (over: Partial<RunInfo> = {}): RunInfo => ({
  id: 'r1', graph_id: 'g1', transform_id: 't', transform_version: '1.0.0', status: 'queued', limit: 12, total: 2,
  finished: 0, failed: 0, created_at: null,
  jobs: [
    { id: 'j1', input_entity_id: 'e1', status: 'queued', cached: false, results: 0, error: null },
    { id: 'j2', input_entity_id: 'e2', status: 'queued', cached: false, results: 0, error: null },
  ],
  ...over,
})
const ev = (e: unknown) => e as RunEvent

describe('applyEvent adversarial', () => {
  // F2-04: el estado nunca debe retroceder tras el fin de la ejecución.
  it('done antes que cualquier job deja la ejecución terminada sin romper', () => {
    const v = applyEvent(fromRun(mkRun(), 'A'), { type: 'done', status: 'done', finished: 2, failed: 0 })
    expect(v.status).toBe('done')
    expect(isFinal(v.status)).toBe(true)
  })

  it('un job que llega después de done no reabre la ejecución', () => {
    let v = applyEvent(fromRun(mkRun(), 'A'), { type: 'done', status: 'done', finished: 2, failed: 0 })
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'running' })
    expect(v.status).toBe('done')
  })

  it('tras cancelled, un job running no devuelve la ejecución a «en curso»', () => {
    let v = applyEvent(fromRun(mkRun(), 'A'), { type: 'cancelled' })
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'running' })
    expect(v.status).toBe('cancelled')
  })

  it('un snapshot tardío que dice «running» no resucita una ejecución ya terminada', () => {
    let v = applyEvent(fromRun(mkRun(), 'A'), { type: 'done', status: 'done', finished: 2, failed: 0 })
    v = applyEvent(v, { type: 'snapshot', run: mkRun({ status: 'running' }) })
    expect(v.status).toBe('done')
  })

  // F2-05: un fallo no rompe el lote; contadores coherentes.
  it('job de un job_id desconocido se ignora y no altera contadores', () => {
    const v = fromRun(mkRun(), 'A')
    const out = applyEvent(v, { type: 'job', job_id: 'zzz', status: 'done', results: 99, cached: true })
    expect([out.finished, out.failed, out.results, out.cached]).toEqual([0, 0, 0, 0])
    expect(Object.keys(out.jobs)).toEqual(['j1', 'j2'])
  })

  it('el mismo job terminado dos veces no se cuenta dos veces', () => {
    let v = fromRun(mkRun(), 'A')
    const e: RunEvent = { type: 'job', job_id: 'j1', status: 'done', results: 3, cached: true }
    v = applyEvent(v, e)
    v = applyEvent(v, e)
    expect([v.finished, v.results, v.cached]).toEqual([1, 3, 1])
  })

  it('un job que falla y luego termina bien (evento repetido distinto) no cuenta como ambos', () => {
    let v = fromRun(mkRun(), 'A')
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'error', error: 'x' })
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'done', results: 1 })
    expect(v.finished + v.failed).toBeLessThanOrEqual(v.total)
    expect(v.failed).toBeLessThanOrEqual(1)
  })

  it('el error de un job aparece en el log aunque se repita el evento', () => {
    let v = fromRun(mkRun(), 'A')
    v = applyEvent(v, { type: 'job', job_id: 'j2', status: 'error', error: 'tiempo agotado (30 s)' })
    expect(v.logs.some((l) => l.message.includes('tiempo agotado'))).toBe(true)
    expect(v.failed).toBe(1)
  })

  it('progress con done > total, negativo, NaN o Infinity no lanza ni contamina contadores', () => {
    const base = fromRun(mkRun(), 'A')
    for (const p of [
      { done: 99, total: 1 }, { done: -5, total: 10 }, { done: 1, total: -1 }, { done: NaN, total: NaN },
      { done: Infinity, total: 1 },
    ]) {
      const out = applyEvent(base, ev({ type: 'progress', job_id: 'j1', ...p }))
      for (const k of ['total', 'finished', 'failed', 'results', 'cached'] as const) {
        expect(Number.isFinite(out[k])).toBe(true)
        expect(out[k]).toBeGreaterThanOrEqual(0)
      }
    }
  })

  it('progress y ops de un job desconocido no crean jobs', () => {
    let v = fromRun(mkRun(), 'A')
    v = applyEvent(v, { type: 'progress', job_id: 'nope', done: 1, total: 2 })
    v = applyEvent(v, { type: 'ops', job_id: 'nope', version: 3 })
    expect(Object.keys(v.jobs)).toEqual(['j1', 'j2'])
  })

  it('tipos desconocidos y objetos sin type no cambian el estado ni lanzan', () => {
    const v = fromRun(mkRun(), 'A')
    for (const e of [{ type: 'otra' }, {}, { type: 7 }, { type: null }, { type: 'constructor' }, { type: '__proto__' }]) {
      expect(() => applyEvent(v, ev(e))).not.toThrow()
      expect(applyEvent(v, ev(e)).status).toBe('queued')
    }
  })

  it('campos ausentes o de tipo erróneo no lanzan', () => {
    const v = fromRun(mkRun(), 'A')
    const bad = [
      { type: 'job' }, { type: 'job', job_id: 1, status: 'done' }, { type: 'job', job_id: 'j1' },
      { type: 'job', job_id: 'j1', status: 'inventado' }, { type: 'job', job_id: 'j1', status: 'done', results: 'muchos' },
      { type: 'log' }, { type: 'log', job_id: 'j1', level: 'fatal', message: 'x' }, { type: 'log', job_id: 'j1', level: 'info', message: 42 },
      { type: 'log', job_id: null, level: 'info', message: null }, { type: 'progress' }, { type: 'done' },
      { type: 'done', status: 'done', finished: 'x', failed: null }, { type: 'snapshot' }, { type: 'snapshot', run: null },
      { type: 'snapshot', run: {} }, { type: 'snapshot', run: { id: 'r1', jobs: 'no' } },
    ]
    for (const e of bad) expect(() => applyEvent(v, ev(e)), JSON.stringify(e)).not.toThrow()
  })

  it('un nivel de log inválido no llega a la vista como nivel inexistente', () => {
    const v = applyEvent(fromRun(mkRun(), 'A'), ev({ type: 'log', job_id: 'j1', level: 'fatal', message: 'x' }))
    for (const l of v.logs) expect(['debug', 'info', 'warning', 'error']).toContain(l.level)
  })

  // F2-04 / §14: como mucho 500 líneas de log.
  it('log: el tope de 500 líneas se respeta con ráfagas y mensajes enormes', () => {
    let v = fromRun(mkRun(), 'A')
    const huge = 'x'.repeat(200_000)
    for (let i = 0; i < MAX_LOG_LINES * 3; i++) v = applyEvent(v, { type: 'log', job_id: 'j1', level: 'info', message: i % 50 === 0 ? huge : String(i) })
    expect(v.logs.length).toBeLessThanOrEqual(MAX_LOG_LINES)
    expect(v.logs.at(-1)!.message.endsWith(String(MAX_LOG_LINES * 3 - 1))).toBe(true)
  })

  it('log: el tope se respeta también con errores de jobs y con snapshots intercalados', () => {
    let v = fromRun(mkRun(), 'A')
    for (let i = 0; i < MAX_LOG_LINES + 50; i++) {
      v = applyEvent(v, { type: 'log', job_id: 'j1', level: 'warning', message: `m${i}` })
      if (i % 100 === 0) v = applyEvent(v, { type: 'snapshot', run: mkRun({ status: 'running' }) })
    }
    v = applyEvent(v, { type: 'job', job_id: 'j2', status: 'error', error: 'boom' })
    expect(v.logs.length).toBeLessThanOrEqual(MAX_LOG_LINES)
  })

  it('log: los números de línea siguen siendo únicos al recortar', () => {
    let v = fromRun(mkRun(), 'A')
    for (let i = 0; i < MAX_LOG_LINES + 30; i++) v = applyEvent(v, { type: 'log', job_id: 'j1', level: 'info', message: String(i) })
    const ns = v.logs.map((l) => l.n)
    expect(new Set(ns).size).toBe(ns.length)
  })

  it('no muta el estado anterior (inmutabilidad)', () => {
    const v = fromRun(mkRun(), 'A')
    const snap = JSON.stringify(v)
    applyEvent(v, { type: 'job', job_id: 'j1', status: 'done', results: 5 })
    applyEvent(v, { type: 'log', job_id: 'j1', level: 'info', message: 'x' })
    expect(JSON.stringify(v)).toBe(snap)
  })

  it('un snapshot con jobs de otro run no pierde el título ni el log', () => {
    let v = applyEvent(fromRun(mkRun(), 'Titulo'), { type: 'log', job_id: 'j1', level: 'info', message: 'a' })
    v = applyEvent(v, { type: 'snapshot', run: mkRun({ jobs: [] }) })
    expect([v.title, v.logs.length]).toEqual(['Titulo', 1])
  })
})

class FakeSocket {
  static all: FakeSocket[] = []
  onmessage: ((m: { data: string }) => void) | null = null
  onclose: ((e?: { code: number }) => void) | null = null
  closed = false
  constructor(readonly url: string) {
    FakeSocket.all.push(this)
  }
  close() {
    this.closed = true
  }
  raw(data: string) {
    this.onmessage?.({ data })
  }
  emit(e: unknown) {
    this.raw(JSON.stringify(e))
  }
}
const info: TransformInfo = {
  id: 't', version: '1.0.0', display_name: 'T', description: '', set: 's', source: 'S', inputs: [], outputs: [], settings: {},
  personal_data: false, active: false, disclaimer: null, disclaimer_accepted: false, requires_api_key: null, applies_to: [],
  quota: { daily: null, monthly: null, used: { day: 0, month: 0 } },
}
const reply = (r: RunInfo) => new Response(JSON.stringify(r), { status: 202 })
const launch = async (id: string, graph = 'g1') => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(reply(mkRun({ id, graph_id: graph })))
  await useRuns.getState().run(info, ['e1'], 12)
  return FakeSocket.all.at(-1)!
}
const view = (id: string) => useRuns.getState().runs.find((r) => r.id === id)

describe('store useRuns adversarial', () => {
  beforeEach(() => {
    FakeSocket.all = []
    sockets.make = (url) => new FakeSocket(url) as unknown as WebSocket
    useRuns.getState().bind('g1')
  })
  afterEach(() => {
    vi.restoreAllMocks()
    useRuns.getState().bind(null)
  })

  // F2-04: mensajes que no son JSON válido no tumban el panel.
  it('mensajes no JSON, vacíos o truncados se ignoran', async () => {
    const ws = await launch('r1')
    for (const raw of ['', 'no json', '{"type":', '\u0000\u0001', 'undefined', 'NaN']) expect(() => ws.raw(raw)).not.toThrow()
    expect(view('r1')!.status).toBe('queued')
  })

  it('JSON hostil: arrays, primitivos, null y __proto__ no lanzan ni contaminan Object.prototype', async () => {
    const ws = await launch('r1')
    const raws = [
      '[]', '[{"type":"done"}]', 'null', '42', '"done"', 'true',
      '{"__proto__":{"polluted":"si"}}', '{"type":"job","job_id":"__proto__","status":"done","results":9}',
      '{"type":"job","job_id":"constructor","status":"done"}', '{"type":"snapshot","run":{"__proto__":{"polluted":"si"}}}',
      '{"type":"log","job_id":"__proto__","level":"info","message":"x"}',
    ]
    for (const raw of raws) expect(() => ws.raw(raw), raw).not.toThrow()
    expect(({} as Record<string, unknown>).polluted).toBeUndefined()
    expect(view('r1')).toBeDefined()
    expect(view('r1')!.finished).toBe(0)
  })

  it('un done con tipos erróneos no deja contadores NaN', async () => {
    const ws = await launch('r1')
    ws.emit({ type: 'done', status: 'done', finished: 'x', failed: null })
    const v = view('r1')!
    expect(Number.isNaN(v.finished)).toBe(false)
    expect(Number.isNaN(v.failed)).toBe(false)
  })

  // F2-04 §14: cortar el WebSocket antes del final se avisa; tras el final no.
  it('cierre sin código antes del final marca conexión perdida', async () => {
    const ws = await launch('r1')
    ws.onclose?.()
    expect(view('r1')!.stale).toBe(true)
  })

  it.each([4401, 4403, 4404, 1006, 1011])('cierre con código %i antes del final marca conexión perdida', async (code) => {
    const ws = await launch('r1')
    ws.onclose?.({ code })
    expect(view('r1')!.stale).toBe(true)
    expect(isFinal(view('r1')!.status)).toBe(false)
  })

  it('cierre normal tras done o cancelled NO marca conexión perdida', async () => {
    const a = await launch('r1')
    a.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    a.onclose?.({ code: 1000 })
    const b = await launch('r2')
    b.emit({ type: 'cancelled' })
    b.onclose?.({ code: 1000 })
    expect(view('r1')!.stale).toBe(false)
    expect(view('r2')!.stale).toBe(false)
  })

  it('un cierre repetido o tardío no lanza ni revive una ejecución descartada', async () => {
    const ws = await launch('r1')
    useRuns.getState().dismiss('r1')
    expect(() => {
      ws.onclose?.({ code: 4404 })
      ws.onclose?.({ code: 4404 })
    }).not.toThrow()
    expect(view('r1')).toBeUndefined()
  })

  it('eventos llegados al store tras descartar la ejecución no la recrean', async () => {
    const ws = await launch('r1')
    useRuns.getState().dismiss('r1')
    ws.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    useRuns.getState().event('r1', { type: 'cancelled' })
    expect(view('r1')).toBeUndefined()
  })

  it('event() de un runId desconocido no crea nada', () => {
    useRuns.getState().event('fantasma', { type: 'cancelled' })
    expect(useRuns.getState().runs).toHaveLength(0)
  })

  // Aislamiento por grafo.
  it('bind a otro grafo cierra los sockets de las ejecuciones abiertas y vacía la lista', async () => {
    const a = await launch('r1')
    const b = await launch('r2')
    useRuns.getState().bind('g2')
    expect(a.closed).toBe(true)
    expect(b.closed).toBe(true)
    expect(useRuns.getState().runs).toHaveLength(0)
    expect(useRuns.getState().graphId).toBe('g2')
  })

  it('bind(null) también cierra los sockets', async () => {
    const a = await launch('r1')
    useRuns.getState().bind(null)
    expect(a.closed).toBe(true)
    expect(useRuns.getState().runs).toHaveLength(0)
  })

  it('un mensaje de un socket ya cerrado por bind no reaparece en el otro grafo', async () => {
    const a = await launch('r1')
    useRuns.getState().bind('g2')
    a.emit({ type: 'job', job_id: 'j1', status: 'done', results: 1 })
    a.onclose?.({ code: 1006 })
    expect(useRuns.getState().runs).toHaveLength(0)
  })

  it('una ejecución que responde la API con otro graph_id no aparece en este grafo', async () => {
    await launch('rX', 'otro-grafo')
    expect(view('rX')).toBeUndefined()
  })

  it('si se cambia de grafo mientras la API aún responde, la ejecución tardía no aparece ni deja socket abierto', async () => {
    let resolve!: (r: Response) => void
    vi.spyOn(globalThis, 'fetch').mockReturnValueOnce(new Promise<Response>((r) => (resolve = r)))
    const p = useRuns.getState().run(info, ['e1'], 12)
    useRuns.getState().bind('g2')
    resolve(reply(mkRun({ id: 'tarde', graph_id: 'g1' })))
    await p.catch(() => undefined)
    expect(useRuns.getState().runs).toHaveLength(0)
    for (const s of FakeSocket.all) expect(s.closed).toBe(true)
  })

  // Recorte.
  it('con más de 30 ejecuciones terminadas se recorta a 30 conservando la más reciente', async () => {
    for (let i = 0; i < MAX_RUNS + 6; i++) {
      const ws = await launch(`r${i}`)
      ws.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    }
    const runs = useRuns.getState().runs
    expect(runs.length).toBeLessThanOrEqual(MAX_RUNS)
    expect(runs[0]!.id).toBe(`r${MAX_RUNS + 5}`)
  })

  it('el recorte no elimina ejecuciones en curso aunque sean más de 30', async () => {
    for (let i = 0; i < MAX_RUNS + 4; i++) await launch(`r${i}`)
    expect(useRuns.getState().runs.filter((r) => !isFinal(r.status))).toHaveLength(MAX_RUNS + 4)
  })

  it('una ejecución recortada deja de tener su socket abierto', async () => {
    const first = await launch('r0')
    first.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    for (let i = 1; i < MAX_RUNS + 2; i++) {
      const ws = await launch(`r${i}`)
      ws.emit({ type: 'done', status: 'done', finished: 1, failed: 0 })
    }
    expect(view('r0')).toBeUndefined()
    expect(first.closed).toBe(true)
  })

  // F2-05: cancelación.
  it('cancelar dos veces seguidas no lanza y deja la ejecución cancelada', async () => {
    const ws = await launch('r1')
    const f = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ status: 'cancelled' }), { status: 200 }))
    await Promise.all([useRuns.getState().cancel('r1'), useRuns.getState().cancel('r1')])
    ws.emit({ type: 'cancelled' })
    expect(view('r1')!.status).toBe('cancelled')
    expect(f.mock.calls.filter((c) => String(c[0]).includes('/cancel')).length).toBeLessThanOrEqual(2)
  })

  it('cancelar una ejecución ya terminada no la cambia', async () => {
    const ws = await launch('r1')
    ws.emit({ type: 'done', status: 'done', finished: 2, failed: 0 })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ status: 'done' }), { status: 200 }))
    await useRuns.getState().cancel('r1').catch(() => undefined)
    expect(view('r1')!.status).toBe('done')
  })

  it('cancelar una ejecución desconocida no lanza ni crea nada', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ detail: 'not_found' }), { status: 404 }))
    await useRuns.getState().cancel('fantasma').catch(() => undefined)
    expect(useRuns.getState().runs).toHaveLength(0)
  })

  it('si la API rechaza la cancelación (409/500) la ejecución sigue en curso', async () => {
    await launch('r1')
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ detail: 'x' }), { status: 409 }))
    await useRuns.getState().cancel('r1').catch(() => undefined)
    expect(isFinal(view('r1')!.status)).toBe(false)
  })

  it('un fallo de red al lanzar no deja una fila fantasma ni un socket', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('network'))
    await expect(useRuns.getState().run(info, ['e1'], 12)).rejects.toBeDefined()
    expect(useRuns.getState().runs).toHaveLength(0)
    expect(FakeSocket.all).toHaveLength(0)
  })

  it('dismiss de una ejecución viva cierra su socket; dismiss de una desconocida no lanza', async () => {
    const ws = await launch('r1')
    useRuns.getState().dismiss('r1')
    expect(ws.closed).toBe(true)
    expect(() => useRuns.getState().dismiss('nada')).not.toThrow()
  })
})
