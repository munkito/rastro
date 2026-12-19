import { describe, expect, it } from 'vitest'
import { opAddEntities, opDelete } from './ops'
import { entity, setup, snapshot } from './testkit'

describe('GraphEngine.pushExternalUndo', () => {
  it('apila una acción externa: un deshacer la ejecuta y vacía el rehacer', async () => {
    const { engine, server } = await setup([entity('a'), entity('b')])
    // acción propia, deshecha: deja algo en el rehacer
    engine.submit([opAddEntities([{ tmp_id: 't', type_id: 'rastro.Domain', value: 'x.com' }])])
    await engine.drain()
    await engine.undo()
    expect(engine.canRedo).toBe(true)

    engine.pushExternalUndo([opDelete(['b'], [])])
    expect(engine.canRedo).toBe(false)
    expect(engine.canUndo).toBe(true)
    await engine.undo()
    expect([...engine.model.entities.keys()]).toEqual(['a'])
    expect(server.entities.has('b')).toBe(false)
    expect(engine.canRedo).toBe(true)
  })

  it('no apila nada si no hay operaciones y avisa del cambio', async () => {
    let changes = 0
    const { engine } = await setup([entity('a')], { onChange: () => changes++ })
    const before = snapshot(engine)
    changes = 0
    engine.pushExternalUndo([])
    expect(engine.canUndo).toBe(false)
    expect(changes).toBe(0)
    engine.pushExternalUndo([opDelete(['a'], [])])
    expect(changes).toBe(1)
    expect(snapshot(engine)).toEqual(before)
  })
})
