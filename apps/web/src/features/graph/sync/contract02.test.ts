import { afterEach, describe, expect, it, vi } from 'vitest'
import { invertEffects } from './invert'
import { opUpdateEntity } from './ops'
import { entity, setup } from './testkit'
import { httpTransport } from './transport'
import type { Effect } from './types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('contrato F1.md v0.2', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('409 con `more`: se piden las páginas que faltan antes del rebase', async () => {
    const op = (seq: number) => ({ seq, op_id: `o${seq}`, type: 'move', payload: {}, effects: [] })
    const f = vi.fn(async (url: string | URL | Request) => {
      const u = String(url)
      if (u.includes('/ops?since=2')) return json({ version: 3, ops: [op(3)] })
      return json({ detail: 'version_conflict', version: 2, more: true, ops: [op(1), op(2)] }, 409)
    })
    vi.stubGlobal('fetch', f)
    const out = await httpTransport('g1').postOps(0, [])
    expect(out).toMatchObject({ kind: 'conflict', version: 3 })
    expect(out.kind === 'conflict' && out.ops.map((o) => o.seq)).toEqual([1, 2, 3])
  })

  it('422 conserva el `type` del servidor para mostrarlo traducido', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ detail: [{ loc: ['ops', 1, 'payload'], msg: 'x', type: 'self_link' }] }, 422)))
    expect(await httpTransport('g1').postOps(0, [])).toEqual({ kind: 'invalid', index: 1, message: 'x', code: 'self_link' })
  })

  it('la inversa va en el orden borrar, actualizar, restaurar, mover', () => {
    const a = entity('a', { x: 1 })
    const b = entity('b')
    const fx: Effect[] = [
      { kind: 'entity_delete', id: 'b', before: b },
      { kind: 'entity_upsert', entity: { ...a, value: 'z', x: 5 }, before: a },
      { kind: 'entity_upsert', entity: entity('n'), before: null },
    ]
    expect(invertEffects(fx).map((o) => o.type)).toEqual(['delete', 'update_entity', 'restore', 'move'])
  })

  it('un update_entity que fusiona pasa la selección a la superviviente', async () => {
    const { engine, maps, server } = await setup([entity('a', { value: 'a.com', value_norm: 'a.com' }), entity('b', { value: 'b.com', value_norm: 'b.com' })])
    engine.submit([opUpdateEntity('a', { value: 'b.com' })])
    await engine.drain()
    expect(maps.at(-1)?.get('a')).toBe('b')
    expect([...engine.model.entities.keys()]).toEqual(['b'])
    expect(server.entities.size).toBe(1)
    await engine.undo()
    expect(server.entities.size).toBe(2)
  })

  it('una respuesta perdida no provoca 409 al reenviar', async () => {
    const { engine, server } = await setup([entity('a')])
    server.loseResponses = 1
    engine.submit([opUpdateEntity('a', { weight: 5 })])
    await engine.drain()
    expect(server.posts.length).toBe(2)
    expect(engine.pendingCount).toBe(0)
    expect(server.entities.get('a')!.weight).toBe(5)
  })
})
