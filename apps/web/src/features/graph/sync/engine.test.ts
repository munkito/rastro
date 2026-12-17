import { describe, expect, it } from 'vitest'
import { opAddEntities, opAddLinks, opDelete, opUpdateEntity } from './ops'
import { entity, setup, snapshot } from './testkit'

const add = (tmp: string, value: string, extra = {}) => opAddEntities([{ tmp_id: tmp, type_id: 'rastro.Domain', value, ...extra }])

describe('GraphEngine', () => {
  it('carga el estado del servidor', async () => {
    const { engine } = await setup([entity('a'), entity('b')])
    expect(engine.model.entities.size).toBe(2)
  })

  it('pinta las altas provisionales y las sustituye por el resultado del servidor con id_map', async () => {
    const { engine, maps, server } = await setup()
    engine.submit([add('tmp1', 'ejemplo.com', { x: 5, y: 6 })])
    const e = engine.model.entities.get('tmp1')!
    expect(e.provisional).toBe(true)
    expect(e.x).toBe(5)
    await engine.drain()
    expect(engine.model.entities.has('tmp1')).toBe(false)
    const [def] = [...engine.model.entities.values()]
    expect(def?.provisional).toBeUndefined()
    expect(def?.id).toBe([...server.entities.keys()][0])
    expect(maps[0]?.get('tmp1')).toBe(def?.id)
  })

  it('al fusionarse con una existente deja solo la existente', async () => {
    const { engine, maps } = await setup([entity('a', { value: 'Ejemplo.com', value_norm: 'ejemplo.com' })])
    engine.submit([add('t', 'ejemplo.com ')])
    await engine.drain()
    expect([...engine.model.entities.keys()]).toEqual(['a'])
    expect(maps[0]?.get('t')).toBe('a')
  })

  it('aplica al momento lo que no fusiona y marca provisional el cambio de valor o tipo', async () => {
    const { engine } = await setup([entity('a')])
    engine.submit([opUpdateEntity('a', { pinned: true })])
    expect(engine.model.entities.get('a')).toMatchObject({ pinned: true })
    expect(engine.model.entities.get('a')?.provisional).toBeUndefined()
    engine.submit([opUpdateEntity('a', { value: 'otro.com' })])
    expect(engine.model.entities.get('a')?.provisional).toBe(true)
    await engine.drain()
    expect(engine.model.entities.get('a')).toMatchObject({ value: 'otro.com', pinned: true })
    expect(engine.model.entities.get('a')?.provisional).toBeUndefined()
  })

  it('rechaza en local una operación sobre una entidad que no existe', async () => {
    const { engine, notices, server } = await setup()
    expect(engine.submit([opUpdateEntity('nope', { pinned: true })])).toBe(false)
    expect(notices).toEqual([{ code: 'dropped' }])
    expect(server.posts).toHaveLength(0)
  })

  it('espera a resolver un id provisional antes de enviar lo que depende de él', async () => {
    const { engine, server } = await setup([entity('b')])
    engine.submit([add('t1', 'x.com')])
    engine.submit([opAddLinks([{ tmp_id: 'l1', source_id: 't1', target_id: 'b' }])])
    expect(engine.model.links.get('l1')).toBeDefined()
    await engine.drain()
    expect(server.posts).toHaveLength(2)
    const link = [...server.links.values()][0]!
    expect(link.source_id).toBe([...server.entities.keys()].find((k) => k !== 'b'))
    expect(engine.model.links.get(link.id)).toBeDefined()
    expect(engine.model.links.has('l1')).toBe(false)
  })

  it('junta en una petición lo que se encola en el mismo turno', async () => {
    const { engine, server } = await setup([entity('a'), entity('b')])
    engine.submit([opUpdateEntity('a', { pinned: true })])
    engine.submit([opUpdateEntity('b', { pinned: true })])
    await engine.drain()
    expect(server.posts).toHaveLength(1)
    expect(server.posts[0]?.ops).toHaveLength(2)
  })

  describe('rebase tras 409', () => {
    it('aplica lo del servidor y reenvía lo propio con la versión nueva', async () => {
      const { engine, server } = await setup([entity('a'), entity('b')])
      server.version = 0
      await server.external([{ op_id: 'ext1', type: 'update_entity', payload: { id: 'a', set: { note: 'ajena' } } }])
      engine.submit([opUpdateEntity('b', { note: 'mia' })])
      await engine.drain()
      expect(server.posts.slice(1).map((p) => p.base)).toEqual([0, 1])
      expect(engine.model.entities.get('a')?.note).toBe('ajena')
      expect(engine.model.entities.get('b')?.note).toBe('mia')
      expect(engine.version).toBe(server.version)
      expect(snapshot(engine).ents).toEqual(
        [...server.entities.values()].sort((a, b) => a.id.localeCompare(b.id)),
      )
    })

    it('descarta y avisa de las operaciones que ya no son válidas', async () => {
      const { engine, server, notices } = await setup([entity('a'), entity('b')])
      await server.external([{ op_id: 'ext1', type: 'delete', payload: { entity_ids: ['a'], link_ids: [] } }])
      engine.submit([opUpdateEntity('a', { note: 'x' })])
      // el cliente aún no sabe que 'a' se borró: la operación se aplica en local y falla al rebasar
      await engine.drain()
      expect(engine.model.entities.has('a')).toBe(false)
      expect(notices.some((n) => n.code === 'dropped')).toBe(true)
      expect(server.entities.has('a')).toBe(false)
      expect(engine.pendingCount).toBe(0)
    })

    it('si la respuesta se pierde, reintenta con el mismo op_id sin duplicar', async () => {
      const { engine, server } = await setup()
      server.loseResponses = 1
      engine.submit([add('t', 'a.com')])
      await engine.drain()
      expect(server.entities.size).toBe(1)
      expect(server.posts).toHaveLength(2)
      expect(server.posts[1]!.ops[0]!.op_id).toBe(server.posts[0]!.ops[0]!.op_id)
      expect(engine.model.entities.size).toBe(1)
      expect(engine.canUndo).toBe(true)
    })

    it('reintenta con el mismo op_id tras un fallo de red', async () => {
      const { engine, server } = await setup()
      server.scripted.push({ kind: 'retry' }, { kind: 'retry' })
      engine.submit([add('t', 'a.com')])
      await engine.drain()
      expect(server.posts).toHaveLength(3)
      expect(new Set(server.posts.map((p) => p.ops[0]!.op_id)).size).toBe(1)
      expect(server.entities.size).toBe(1)
    })
  })

  it('con un 422 descarta la acción rechazada y conserva el resto', async () => {
    const { engine, server, notices } = await setup([entity('a')])
    server.scripted.push({ kind: 'invalid', index: 0, message: 'malo' })
    engine.submit([opUpdateEntity('a', { pinned: true })])
    await engine.drain()
    expect(notices).toContainEqual({ code: 'rejected', message: 'malo' })
    expect(engine.model.entities.get('a')?.pinned).toBe(false)
    expect(engine.pendingCount).toBe(0)
  })

  it('con un error fatal revierte todo lo pendiente', async () => {
    const { engine, server, notices } = await setup([entity('a')])
    server.scripted.push({ kind: 'fatal', code: 'forbidden' })
    engine.submit([opUpdateEntity('a', { pinned: true })])
    await engine.drain()
    expect(notices).toContainEqual({ code: 'fatal', detail: 'forbidden' })
    expect(engine.model.entities.get('a')?.pinned).toBe(false)
  })

  describe('deshacer y rehacer', () => {
    it('deshace un alta y la rehace con el mismo id', async () => {
      const { engine, server } = await setup()
      engine.submit([add('t', 'a.com')])
      await engine.drain()
      const id = [...server.entities.keys()][0]!
      await engine.undo()
      expect(engine.model.entities.size).toBe(0)
      expect(server.entities.size).toBe(0)
      expect(engine.canRedo).toBe(true)
      await engine.redo()
      expect([...engine.model.entities.keys()]).toEqual([id])
    })

    it('deshace un borrado con sus enlaces', async () => {
      const { engine, server } = await setup([entity('a'), entity('b')])
      engine.submit([opAddLinks([{ tmp_id: 'l', source_id: 'a', target_id: 'b' }])])
      await engine.drain()
      const before = snapshot(engine)
      engine.submit([opDelete(['a'])])
      await engine.drain()
      expect(engine.model.links.size).toBe(0)
      await engine.undo()
      expect(snapshot(engine)).toEqual(before)
      expect(server.links.size).toBe(1)
    })

    it('una acción nueva vacía lo rehacible', async () => {
      const { engine } = await setup([entity('a')])
      engine.submit([opUpdateEntity('a', { pinned: true })])
      await engine.undo()
      expect(engine.canRedo).toBe(true)
      engine.submit([opUpdateEntity('a', { weight: 5 })])
      expect(engine.canRedo).toBe(false)
    })

    it('deshacer espera a que se confirmen las pendientes', async () => {
      const { engine } = await setup([entity('a')])
      engine.submit([opUpdateEntity('a', { pinned: true })])
      await engine.undo()
      expect(engine.model.entities.get('a')?.pinned).toBe(false)
    })
  })
})
