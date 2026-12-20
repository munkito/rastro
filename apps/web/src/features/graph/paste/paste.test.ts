import { afterEach, describe, expect, it } from 'vitest'
import { PASTE_CHUNK, useGraphStore } from '../store'
import { FakeServer } from '../sync/fakeServer'
import type { Op, PostOutcome, Transport } from '../sync/types'
import { DETECT_TYPES } from './detectFixtures'

const st = () => useGraphStore.getState()
const open = (transport: Transport = new FakeServer(), readOnly = false) =>
  st().open({ transport, types: DETECT_TYPES, icons: {}, readOnly })

/** 1.000 valores mezclados y únicos: IP, dominios y correos en proporción 1:1:1. */
function mixed(n: number): { text: string; expect: Record<string, number> } {
  const lines: string[] = []
  const expect: Record<string, number> = {}
  const bump = (k: string) => (expect[k] = (expect[k] ?? 0) + 1)
  for (let i = 0; i < n; i++) {
    const k = i % 3
    if (k === 0) {
      lines.push(`10.${(i >> 8) & 255}.${i & 255}.${(i * 7) % 250}`)
      bump('rastro.IPv4Address')
    } else if (k === 1) {
      lines.push(`host${i}.ejemplo${i % 17}.com`)
      bump('rastro.Domain')
    } else {
      lines.push(`user${i}@correo${i % 13}.org`)
      bump('rastro.EmailAddress')
    }
  }
  return { text: lines.join('\n'), expect }
}

describe('pegar texto (F1-07)', () => {
  afterEach(() => st().close())

  it('1.000 IP, dominios y correos mezclados crean 1.000 entidades del tipo correcto en menos de 3 s', async () => {
    await open()
    const { text, expect: want } = mixed(1000)
    const t0 = performance.now()
    const r = await st().pasteText(text, { x: 0, y: 0 })
    const ms = performance.now() - t0
    console.info(`[F1-07] pegar 1.000 entidades en el cliente: ${ms.toFixed(0)} ms (análisis + alta provisional + espejo de graphology)`)
    expect(r!.items).toHaveLength(1000)
    expect(ms).toBeLessThan(3000)
    const model = st().engine!.model
    expect(model.entities.size).toBe(1000)
    expect(st().graph.order).toBe(1000)
    const got: Record<string, number> = {}
    for (const e of model.entities.values()) got[e.type_id] = (got[e.type_id] ?? 0) + 1
    expect(got).toEqual(want)
    expect(st().selection).toHaveLength(1000)
    expect(st().notice).toMatchObject({ code: 'pasted', created: 1000 })
  })

  it('con el servidor, las 1.000 acaban confirmadas y la selección sigue sobre ellas', async () => {
    const server = new FakeServer()
    await open(server)
    await st().pasteText(mixed(1000).text, { x: 0, y: 0 })
    const t0 = performance.now()
    await st().engine!.drain()
    console.info(`[F1-07] 1.000 entidades confirmadas por el servidor falso: ${(performance.now() - t0).toFixed(0)} ms`)
    expect(server.entities.size).toBe(1000)
    expect([...st().engine!.model.entities.values()].every((e) => !e.provisional)).toBe(true)
    expect(new Set(st().selection).size).toBe(1000)
    expect(st().selection.every((id) => server.entities.has(id))).toBe(true)
  })

  it('se colocan en una rejilla alrededor del centro de la vista', async () => {
    await open()
    await st().pasteText(mixed(100).text, { x: 500, y: -300 })
    const es = [...st().engine!.model.entities.values()]
    const mx = es.reduce((a, e) => a + e.x, 0) / es.length
    const my = es.reduce((a, e) => a + e.y, 0) / es.length
    expect(Math.abs(mx - 500)).toBeLessThan(1)
    expect(Math.abs(my + 300)).toBeLessThan(1)
    expect(new Set(es.map((e) => `${e.x},${e.y}`)).size).toBe(100)
  })

  it('más de 5.000 se parten en operaciones de 5.000 o menos y en peticiones de 10.000 como mucho', async () => {
    const posts: Op[][] = []
    const transport: Transport = {
      getState: async () => ({ version: 0, entities: [], links: [] }),
      postOps: async (_base, ops): Promise<PostOutcome> => {
        posts.push(ops)
        return { kind: 'ok', version: posts.length, results: ops.map((o, i) => ({ op_id: o.op_id, seq: i, effects: [] })) }
      },
    }
    await open(transport)
    await st().pasteText(mixed(12_000).text, { x: 0, y: 0 })
    await st().engine!.drain()
    const sizes = posts.flat().map((o) => (o.type === 'add_entities' ? o.payload.entities.length : -1))
    expect(sizes).toEqual([PASTE_CHUNK, PASTE_CHUNK, 2000])
    expect(posts.map((p) => p.length)).toEqual([2, 1])
  })

  it('todo el pegado es una sola acción: un deshacer lo quita entero', async () => {
    const server = new FakeServer()
    await open(server)
    await st().pasteText(mixed(300).text, { x: 0, y: 0 })
    await st().engine!.drain()
    expect(st().canUndo).toBe(true)
    await st().engine!.undo()
    expect(server.entities.size).toBe(0)
    expect(st().entityCount).toBe(0)
  })

  it('en solo lectura no hace nada; sin nada que pegar avisa', async () => {
    await open(new FakeServer(), true)
    expect(await st().pasteText('192.0.2.1', { x: 0, y: 0 })).toBeNull()
    expect(st().entityCount).toBe(0)
    st().close()
    await open()
    await st().pasteText('   \n  ', { x: 0, y: 0 })
    expect(st().notice).toMatchObject({ code: 'pasted', created: 0 })
  })
})
