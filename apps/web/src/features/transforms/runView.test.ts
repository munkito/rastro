import { describe, expect, it } from 'vitest'
import type { RunInfo } from './api'
import { MAX_LOG_LINES, applyEvent, fromRun } from './runView'

const run = (over: Partial<RunInfo> = {}): RunInfo => ({
  id: 'r1', graph_id: 'g', transform_id: 'core.dns.domain_to_ipv4', transform_version: '1.0.0', status: 'queued',
  limit: 12, total: 2, finished: 0, failed: 0, created_at: null,
  jobs: [
    { id: 'j1', input_entity_id: 'e1', status: 'queued', cached: false, results: 0, error: null },
    { id: 'j2', input_entity_id: 'e2', status: 'queued', cached: false, results: 0, error: null },
  ],
  ...over,
})

describe('vista de una ejecución', () => {
  it('sigue los jobs hasta el final, con caché, resultados y errores', () => {
    let v = fromRun(run(), 'A')
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'running' })
    expect(v.status).toBe('running')
    v = applyEvent(v, { type: 'log', job_id: 'j1', level: 'info', message: 'hola' })
    v = applyEvent(v, { type: 'job', job_id: 'j1', status: 'done', cached: true, results: 3 })
    v = applyEvent(v, { type: 'job', job_id: 'j2', status: 'error', error: 'tiempo agotado (30 s)' })
    expect([v.finished, v.failed, v.cached, v.results]).toEqual([2, 1, 1, 3])
    expect(v.logs.map((l) => l.message)).toEqual(['hola', 'tiempo agotado (30 s)'])
    v = applyEvent(v, { type: 'done', status: 'done', finished: 2, failed: 1 })
    expect(v.status).toBe('done')
  })

  it('ignora jobs desconocidos y eventos sin efecto', () => {
    const v = fromRun(run(), 'A')
    expect(applyEvent(v, { type: 'job', job_id: 'otro', status: 'done' })).toBe(v)
    expect(applyEvent(v, { type: 'ping' })).toBe(v)
    expect(applyEvent(v, { type: 'cancelled' }).status).toBe('cancelled')
  })

  it('el snapshot repone el estado y conserva el log', () => {
    let v = applyEvent(fromRun(run(), 'A'), { type: 'log', job_id: 'j1', level: 'warning', message: 'x' })
    v = applyEvent(v, { type: 'snapshot', run: run({ status: 'done', finished: 2 }) })
    expect([v.status, v.finished, v.logs.length, v.title]).toEqual(['done', 2, 1, 'A'])
  })

  it('el log tiene tope', () => {
    let v = fromRun(run(), 'A')
    for (let i = 0; i < MAX_LOG_LINES + 20; i++) v = applyEvent(v, { type: 'log', job_id: 'j1', level: 'info', message: String(i) })
    expect(v.logs).toHaveLength(MAX_LOG_LINES)
    expect(v.logs.at(-1)!.message).toBe(String(MAX_LOG_LINES + 19))
  })
})
