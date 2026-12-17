import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MoveBatcher } from './moves'
import { entity, setup } from './testkit'

describe('MoveBatcher (F1-12)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('arrastrar 2 s a 60 fps genera una sola operación', async () => {
    const emit = vi.fn()
    const b = new MoveBatcher(emit)
    for (let t = 0; t < 2000; t += 16) {
      b.move('a', t, t)
      await vi.advanceTimersByTimeAsync(16)
    }
    expect(emit).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(500)
    expect(emit).toHaveBeenCalledTimes(1)
    const last = emit.mock.calls[0]![0] as { id: string; x: number }[]
    expect(last).toHaveLength(1)
    expect(last[0]!.x).toBeGreaterThan(1900)
  })

  it('agrupa varios nodos que vencen a la vez y soltar envía ya', async () => {
    const emit = vi.fn()
    const b = new MoveBatcher(emit)
    b.move('a', 1, 1)
    b.move('b', 2, 2)
    await vi.advanceTimersByTimeAsync(500)
    expect(emit).toHaveBeenCalledTimes(1)
    expect(emit.mock.calls[0]![0]).toHaveLength(2)
    b.move('a', 3, 3)
    b.flush(['a'])
    expect(emit).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1000)
    expect(emit).toHaveBeenCalledTimes(2)
  })

  it('un nodo quieto no espera a otro que sigue moviéndose', async () => {
    const emit = vi.fn()
    const b = new MoveBatcher(emit)
    b.move('a', 1, 1)
    for (let i = 0; i < 40; i++) {
      b.move('b', i, i)
      await vi.advanceTimersByTimeAsync(16)
    }
    expect(emit).toHaveBeenCalledTimes(1)
    expect(emit.mock.calls[0]![0]).toEqual([{ id: 'a', x: 1, y: 1 }])
  })

  it('el motor ve el movimiento al instante y manda una operación al servidor', async () => {
    const { engine, server } = await setup([entity('a')], { moveDelay: 500 })
    for (let t = 0; t < 2000; t += 16) {
      engine.moveTo('a', t, 2 * t)
      await vi.advanceTimersByTimeAsync(16)
    }
    expect(engine.model.entities.get('a')?.x).toBeGreaterThan(1900)
    expect(server.posts).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(600)
    await engine.drain()
    expect(server.posts).toHaveLength(1)
    expect(server.posts[0]!.ops[0]!.type).toBe('move')
    expect(server.entities.get('a')?.x).toBeGreaterThan(1900)
    await engine.undo()
    expect(engine.model.entities.get('a')).toMatchObject({ x: 0, y: 0 })
  })
})
