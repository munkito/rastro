import { describe, expect, it } from 'vitest'
import type { MachineRunEvent } from './api'
import { applyMachineEvent, fromMachineRun, MAX_PRODUCED } from './runState'
import { baseRun } from './testkit'


const apply = (evs: MachineRunEvent[], v = fromMachineRun(baseRun())) => evs.reduce(applyMachineEvent, v)

describe('estado de una ejecución de machine', () => {
  it('sigue los pasos: empieza, termina y guarda lo producido por número de paso', () => {
    const v = apply([
      { type: 'status', status: 'running', step_index: 0, step_seq: 1 },
      { type: 'step_started', seq: 1, path: '0', index: 0, kind: 'run' },
      { type: 'step_finished', seq: 1, path: '0', index: 0, kind: 'run', status: 'done', outputs: 2, produced: ['a', 'b'], note: null },
      { type: 'step_started', seq: 2, path: '1', index: 1, kind: 'filter' },
    ])
    expect(v.run.status).toBe('running')
    expect(v.run.steps!.map((s) => [s.seq, s.status, s.outputs])).toEqual([[1, 'done', 2], [2, 'running', null]])
    expect(v.produced).toEqual({ 0: ['a', 'b'] })
  })

  it('un paso repetido (mismo seq) se actualiza, no se duplica', () => {
    const v = apply([
      { type: 'step_started', seq: 1, path: '0', index: 0, kind: 'run' },
      { type: 'step_started', seq: 1, path: '0', index: 0, kind: 'run' },
    ])
    expect(v.run.steps).toHaveLength(1)
  })

  it('la pregunta deja la ejecución esperando y el final la quita', () => {
    const prompt = { prompt_id: 'p1', text: '¿Seguir?', expires_at: '2026-12-21T11:00:00Z', implicit: false, reasons: [] }
    let v = apply([{ type: 'prompt', prompt }])
    expect([v.run.status, v.run.prompt?.prompt_id]).toEqual(['waiting_user', 'p1'])
    v = apply([{ type: 'cancelled', error: { code: 'prompt_timeout', message: 'Sin respuesta' } }], v)
    expect([v.run.status, v.run.prompt, v.run.error?.code]).toEqual(['cancelled', null, 'prompt_timeout'])
  })

  it('pausa y reanudar', () => {
    const v = apply([{ type: 'paused' }])
    expect(v.run.status).toBe('paused')
    expect(apply([{ type: 'resumed' }], v).run.status).toBe('running')
  })

  it('un final no se deshace con eventos tardíos', () => {
    const v = apply([
      { type: 'done', error: null },
      { type: 'status', status: 'running', step_index: 2, step_seq: 3 },
      { type: 'snapshot', run: baseRun({ status: 'running' }) },
      { type: 'resumed' },
    ])
    expect(v.run.status).toBe('done')
  })

  it('ignora eventos rotos que llegan de la red', () => {
    const v0 = fromMachineRun(baseRun())
    const bad = [
      { type: 'snapshot', run: null },
      { type: 'step_finished', seq: 'x', index: 0, produced: 'a' },
      { type: 'step_finished', seq: 1, index: -1, produced: [] },
      { type: 'prompt', prompt: null },
      { type: 'status', status: 'nope' },
      { type: '__proto__' },
    ] as unknown as MachineRunEvent[]
    expect(apply(bad, v0)).toEqual(v0)
  })

  it('lo producido por un paso se acota y solo guarda textos', () => {
    const many = Array.from({ length: MAX_PRODUCED + 5 }, (_, i) => `e${i}`)
    const v = apply([{ type: 'step_finished', seq: 1, path: '0', index: 0, kind: 'run', status: 'done', outputs: 1, produced: [...many, 3 as unknown as string], note: null }])
    expect(v.produced[0]).toHaveLength(MAX_PRODUCED)
  })

  it('el snapshot trae los pasos y conserva lo producido', () => {
    let v = apply([{ type: 'step_finished', seq: 1, path: '0', index: 0, kind: 'run', status: 'done', outputs: 1, produced: ['a'], note: null }])
    v = apply([{ type: 'snapshot', run: baseRun({ status: 'running', steps: [{ seq: 1, path: '0', index: 0, kind: 'run', status: 'done', transform_run_ids: [], inputs: 1, outputs: 1, note: null, op_seq_from: null, op_seq_to: null, started_at: null, finished_at: null }] }) }], v)
    expect(v.run.steps).toHaveLength(1)
    expect(v.produced[0]).toEqual(['a'])
  })

  it('apunta el intervalo de operaciones de un delete_unselected', () => {
    const v = apply([{ type: 'step_finished', seq: 4, path: '3', index: 3, kind: 'delete_unselected', status: 'done', outputs: 0, produced: [], note: null, op_seq_from: 10, op_seq_to: 10 }])
    expect([v.run.steps![0]!.op_seq_from, v.run.steps![0]!.op_seq_to]).toEqual([10, 10])
  })
})
