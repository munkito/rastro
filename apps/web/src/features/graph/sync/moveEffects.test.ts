import { describe, expect, it } from 'vitest'
import { invertEffects } from './invert'
import { opMove } from './ops'
import { entity, setup } from './testkit'
import type { Effect } from './types'

describe('entity_move (docs/api/F1.md §3.2)', () => {
  it('la inversa de mover es una sola operación move a la posición de antes', () => {
    const fx: Effect[] = [
      { kind: 'entity_move', id: 'a', x: 5, y: 6, before: { x: 1, y: 2 } },
      { kind: 'entity_move', id: 'b', x: 7, y: 8, before: { x: 3, y: 4 } },
    ]
    expect(invertEffects(fx)).toEqual([
      { type: 'move', payload: { positions: [{ id: 'b', x: 3, y: 4 }, { id: 'a', x: 1, y: 2 }] } },
    ])
  })

  it('un upsert que solo cambia la posición no genera update_entity al deshacer', () => {
    const before = entity('a', { x: 1, y: 2, properties: { k: { b: 1, a: 2 } } })
    const after = { ...before, x: 9, properties: { k: { a: 2, b: 1 } } }
    expect(invertEffects([{ kind: 'entity_upsert', entity: after, before }]).map((o) => o.type)).toEqual(['move'])
    const noted = { ...before, note: 'n' }
    expect(invertEffects([{ kind: 'entity_upsert', entity: noted, before }]).map((o) => o.type)).toEqual(['update_entity'])
  })

  it('mover 5.000 entidades y deshacerlo son dos peticiones de una operación cada una', async () => {
    const ids = Array.from({ length: 5000 }, (_, i) => `e${i}`)
    const { engine, server } = await setup(ids.map((id) => entity(id)))
    engine.submit([opMove(ids.map((id, i) => ({ id, x: i + 1, y: -i })))])
    await engine.drain()
    const fx = server.log.at(-1)!.effects
    expect(fx).toHaveLength(5000)
    expect(fx.every((f) => f.kind === 'entity_move')).toBe(true)
    await engine.undo()
    expect(server.posts).toHaveLength(2)
    expect(server.posts[1]!.ops.map((o) => o.type)).toEqual(['move'])
    expect(engine.model.entities.get('e42')).toMatchObject({ x: 0, y: 0 })
    expect(server.entities.get('e42')).toMatchObject({ x: 0, y: 0 })
  })

  it('un movimiento de otro cliente no pisa un arrastre en curso', async () => {
    const { engine, server } = await setup([entity('a'), entity('b')])
    engine.dragging.add('a')
    engine.moveTo('a', 50, 50)
    await server.postOps(server.version, [{ op_id: 'x1', ...opMove([{ id: 'a', x: 1, y: 1 }, { id: 'b', x: 2, y: 2 }]) }])
    await engine.refresh()
    expect(engine.model.entities.get('a')).toMatchObject({ x: 50, y: 50 })
    expect(engine.model.entities.get('b')).toMatchObject({ x: 2, y: 2 })
  })

  it('la confirmación de un movimiento anterior no hace saltar el arrastre en curso', async () => {
    const { engine, server } = await setup([entity('a')])
    engine.dragging.add('a')
    engine.moveTo('a', 10, 10)
    engine.moves.flush(['a'])
    engine.moveTo('a', 20, 20)
    await engine.drain()
    expect(server.entities.get('a')).toMatchObject({ x: 10, y: 10 })
    expect(engine.model.entities.get('a')).toMatchObject({ x: 20, y: 20 })
    engine.endDrag(['a'])
    await engine.drain()
    expect(server.entities.get('a')).toMatchObject({ x: 20, y: 20 })
  })
})
