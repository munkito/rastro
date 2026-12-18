import { describe, expect, it } from 'vitest'
import { entity, setup, snapshot } from './testkit'
import { opAddEntities, opUpdateEntity } from './ops'
import type { Op } from './types'

describe('refresh: operaciones de otros (transforms, ADR 0004)', () => {
  it('trae lo que aplicó el servidor y queda igual que él', async () => {
    const { server, engine } = await setup([entity('a')])
    await server.external([{ op_id: 'x1', ...opAddEntities([{ tmp_id: 't1', type_id: 'rastro.IPv4Address', value: '192.0.2.1', x: 0, y: 0 }]) } as Op])
    await engine.refresh()
    expect(engine.version).toBe(server.version)
    expect(engine.model.entities.size).toBe(2)
    expect(snapshot(engine).ents.map((e) => e.value).sort()).toEqual(['192.0.2.1', 'a'])
  })

  it('sin cambios no hace nada y conserva lo pendiente propio', async () => {
    const { server, engine } = await setup([entity('a')])
    const v = engine.version
    await engine.refresh()
    expect(engine.version).toBe(v)
    engine.submit([opUpdateEntity('a', { note: 'mía' })])
    await server.external([{ op_id: 'x2', ...opUpdateEntity('a', { weight: 3 }) } as Op])
    await engine.refresh() // hay un envío en curso: lo integra su 409
    await engine.drain()
    const a = engine.model.entities.get('a')!
    expect([a.note, a.weight]).toEqual(['mía', 3])
    expect(engine.version).toBe(server.version)
  })

  it('un transporte sin getOps no falla', async () => {
    const { server, engine } = await setup([entity('a')])
    ;(server as { getOps?: unknown }).getOps = undefined
    await expect(engine.refresh()).resolves.toBeUndefined()
  })
})
