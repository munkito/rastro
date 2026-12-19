import { afterEach, describe, expect, it } from 'vitest'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import { TYPES } from '../graph/testTypes'
import { layoutInput, moveBodies } from './applyLayout'
import { circular } from './layouts'

describe('un layout es una sola acción (F3a-07)', () => {
  afterEach(() => useGraphStore.getState().close())

  it('mueve las no fijadas y un deshacer lo devuelve todo a su sitio', async () => {
    const server = new FakeServer()
    server.seed([entity('a', { x: 0, y: 0 }), entity('b', { x: 1, y: 0 }), entity('c', { x: 2, y: 0, pinned: true }), entity('d', { x: 3, y: 0 })])
    const st = useGraphStore.getState
    await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    const engine = st().engine!
    const { nodes } = layoutInput(engine.model, null, new Set())
    expect(engine.submit(moveBodies(nodes, circular(nodes)))).toBe(true)
    await engine.drain()
    const at = (id: string) => ({ x: server.entities.get(id)!.x, y: server.entities.get(id)!.y })
    expect(at('a')).not.toEqual({ x: 0, y: 0 })
    expect(at('c')).toEqual({ x: 2, y: 0 })
    st().undo()
    await engine.drain()
    await new Promise((r) => setTimeout(r, 0))
    await engine.drain()
    expect([at('a'), at('b'), at('c'), at('d')]).toEqual([
      { x: 0, y: 0 },
      { x: 1, y: 0 },
      { x: 2, y: 0 },
      { x: 3, y: 0 },
    ])
  })
})
