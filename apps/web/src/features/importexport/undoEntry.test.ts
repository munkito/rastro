import { afterEach, describe, expect, it } from 'vitest'
import { mockFetch } from '@/test/utils'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import type { CommittedOp, Effect } from '../graph/sync/types'
import { TYPES } from '../graph/testTypes'
import { applyImportToOpenGraph, importInverse, splitInverse } from './undoEntry'
import type { ImportJob } from './types'

const created = (id: string): Effect => ({ kind: 'entity_upsert', entity: entity(id), before: null })
const merged = (id: string): Effect => ({ kind: 'entity_upsert', entity: entity(id, { note: 'nueva' }), before: entity(id, { note: 'vieja' }) })
const op = (seq: number, effects: Effect[]): CommittedOp => ({ seq, op_id: `o${seq}`, type: 'add_entities', payload: {}, effects })

/** Un servidor de /ops que pagina de verdad (como el real: `version` = seq de la última si hay `limit`). */
function opsServer(all: CommittedOp[]) {
  const urls: string[] = []
  mockFetch((url) => {
    urls.push(url)
    const q = new URL(url, 'http://x').searchParams
    const since = Number(q.get('since'))
    const limit = Number(q.get('limit'))
    const rest = all.filter((o) => o.seq > since)
    const ops = rest.slice(0, limit)
    return { body: { version: ops.length === limit ? ops[ops.length - 1]!.seq : (all[all.length - 1]?.seq ?? 0), ops } }
  })
  return urls
}

const job = (over: Partial<ImportJob> = {}) => ({ graph_id: 'g1', seq_from: 3, seq_to: 5, ...over }) as ImportJob

describe('importInverse', () => {
  it('lee solo seq_from..seq_to y junta sus efectos: borra lo creado y restaura lo fusionado', async () => {
    const urls = opsServer([op(2, [created('antes')]), op(3, [created('a')]), op(4, [merged('b')]), op(5, [created('c')]), op(6, [created('despues')])])
    const inv = await importInverse(job())
    expect(urls[0]).toBe('/api/graphs/g1/ops?since=2&limit=1000')
    expect(inv).toHaveLength(2)
    expect(inv[0]).toMatchObject({ type: 'delete', payload: { entity_ids: ['c', 'a'] } })
    expect(inv[1]).toMatchObject({ type: 'update_entity', payload: { id: 'b', set: { note: 'vieja' } } })
  })

  it('pagina hasta cubrir seq_to y no pide más de la cuenta', async () => {
    const all = Array.from({ length: 2500 }, (_, i) => op(i + 1, [created(`e${i + 1}`)]))
    const urls = opsServer(all)
    const inv = await importInverse(job({ seq_from: 1, seq_to: 2200 }))
    expect(urls).toEqual([
      '/api/graphs/g1/ops?since=0&limit=1000',
      '/api/graphs/g1/ops?since=1000&limit=1000',
      '/api/graphs/g1/ops?since=2000&limit=1000',
    ])
    // el borrado sale en trozos de 2.000; entre todos, las 2.200 creadas
    const ids = inv.flatMap((o) => (o.type === 'delete' ? o.payload.entity_ids : []))
    expect(ids).toHaveLength(2200)
    expect(new Set(ids).size).toBe(2200)
  })

  it('sin rango de operaciones (importación vacía) no hay nada que deshacer ni se pide nada', async () => {
    const urls = opsServer([])
    expect(await importInverse(job({ seq_from: null, seq_to: null }))).toEqual([])
    expect(urls).toEqual([])
  })
})

describe('splitInverse', () => {
  it('parte un borrado enorme en trozos, enlaces antes que entidades', () => {
    const ids = Array.from({ length: 4500 }, (_, i) => `e${i}`)
    const links = Array.from({ length: 2100 }, (_, i) => `l${i}`)
    const out = splitInverse([{ type: 'delete', payload: { entity_ids: ids, link_ids: links } }])
    expect(out.map((o) => (o.type === 'delete' ? [o.payload.link_ids.length, o.payload.entity_ids.length] : []))).toEqual([
      [2000, 0],
      [100, 0],
      [0, 2000],
      [0, 2000],
      [0, 500],
    ])
  })
  it('deja intactas las operaciones pequeñas', () => {
    const ops = [{ type: 'delete' as const, payload: { entity_ids: ['a'], link_ids: [] } }]
    expect(splitInverse(ops)).toEqual(ops)
  })
})

describe('applyImportToOpenGraph', () => {
  afterEach(() => useGraphStore.getState().close())

  it('apila UNA sola entrada en deshacer y vacía el rehacer', async () => {
    const server = new FakeServer()
    server.seed([entity('a')])
    await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    opsServer([op(3, [created('x')]), op(4, [created('y')]), op(5, [merged('a')])])
    const engine = useGraphStore.getState().engine!
    expect(engine.undoDepth).toBe(0)
    expect(await applyImportToOpenGraph(job())).toBe(true)
    expect(engine.undoDepth).toBe(1)
    expect(useGraphStore.getState().canUndo).toBe(true)
  })

  it('si no se pueden leer las operaciones no apila nada y no falla', async () => {
    const server = new FakeServer()
    await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    mockFetch(() => ({ status: 500, body: { detail: 'x' } }))
    expect(await applyImportToOpenGraph(job())).toBe(false)
    expect(useGraphStore.getState().engine!.undoDepth).toBe(0)
  })

  it('sin grafo abierto no hace nada', async () => {
    expect(await applyImportToOpenGraph(job())).toBe(false)
  })
})
