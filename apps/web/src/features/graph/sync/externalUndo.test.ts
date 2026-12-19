import { describe, expect, it } from 'vitest'
import { opAddEntities, opDelete, opMove } from './ops'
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

  it("'quiet' aplica y sincroniza sin apilar deshacer ni vaciar el rehacer (la colocación tras importar)", async () => {
    const { engine, server } = await setup([entity('a'), entity('b')])
    engine.submit([opAddEntities([{ tmp_id: 't', type_id: 'rastro.Domain', value: 'x.com' }])])
    await engine.drain()
    await engine.undo()
    expect(engine.canRedo).toBe(true)
    const depth = engine.undoDepth
    expect(engine.submit([opMove([{ id: 'a', x: 500, y: 600 }])], 'quiet')).toBe(true)
    await engine.drain()
    expect(engine.undoDepth).toBe(depth)
    expect(engine.canRedo).toBe(true)
    expect(engine.model.entities.get('a')).toMatchObject({ x: 500, y: 600 })
    expect(server.entities.get('a')).toMatchObject({ x: 500, y: 600 })
  })

  it("'quiet' que no se puede aplicar no avisa: el usuario no pidió esa colocación", async () => {
    const { engine, notices } = await setup([entity('a')])
    expect(engine.submit([opMove([{ id: 'nope', x: 1, y: 1 }])], 'quiet')).toBe(false)
    await engine.drain()
    expect(notices).toEqual([])
  })
})
