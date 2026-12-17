import * as fc from 'fast-check'
import { describe, expect, it } from 'vitest'
import type { GraphEngine } from './engine'
import { opAddEntities, opAddLinks, opDelete, opMove, opUpdateEntity, opUpdateLink } from './ops'
import type { OpBody } from './types'
import { entity, setup, snapshot } from './testkit'

type Cmd =
  | { k: 'add'; v: number; t: number; x: number }
  | { k: 'upd'; i: number; f: number; n: number }
  | { k: 'del'; i: number }
  | { k: 'link'; i: number; j: number; l: number }
  | { k: 'ulink'; i: number; n: number }
  | { k: 'dlink'; i: number }
  | { k: 'move'; i: number; x: number; y: number }

const TYPES = ['rastro.Domain', 'rastro.IPv4Address', 'rastro.Person']
const int = fc.nat({ max: 50 })
const cmd: fc.Arbitrary<Cmd> = fc.oneof(
  fc.record({ k: fc.constant('add' as const), v: fc.nat({ max: 6 }), t: fc.nat({ max: 2 }), x: int }),
  fc.record({ k: fc.constant('upd' as const), i: int, f: fc.nat({ max: 3 }), n: fc.nat({ max: 5 }) }),
  fc.record({ k: fc.constant('del' as const), i: int }),
  fc.record({ k: fc.constant('link' as const), i: int, j: int, l: fc.nat({ max: 1 }) }),
  fc.record({ k: fc.constant('ulink' as const), i: int, n: fc.nat({ max: 3 }) }),
  fc.record({ k: fc.constant('dlink' as const), i: int }),
  fc.record({ k: fc.constant('move' as const), i: int, x: int, y: int }),
)

const pickId = (ids: string[], i: number) => (ids.length ? ids[i % ids.length]! : null)

function toOp(engine: GraphEngine, c: Cmd, n: number): OpBody | null {
  const eids = [...engine.model.entities.keys()].sort()
  const lids = [...engine.model.links.keys()].sort()
  switch (c.k) {
    case 'add':
      return opAddEntities([{ tmp_id: `tmp${n}`, type_id: TYPES[c.t]!, value: `valor${c.v}`, x: c.x, y: c.x }])
    case 'upd': {
      const id = pickId(eids, c.i)
      if (!id) return null
      const set = [{ pinned: c.n % 2 === 0 }, { weight: c.n }, { note: `n${c.n}` }, { bookmark: c.n % 2 ? 'red' : null }][c.f]!
      return opUpdateEntity(id, set)
    }
    case 'del': {
      const id = pickId(eids, c.i)
      return id ? opDelete([id]) : null
    }
    case 'link': {
      const a = pickId(eids, c.i)
      const b = pickId(eids, c.j)
      return a && b ? opAddLinks([{ tmp_id: `lt${n}`, source_id: a, target_id: b, label: `l${c.l}` }]) : null
    }
    case 'ulink': {
      const id = pickId(lids, c.i)
      return id ? opUpdateLink(id, { thickness: c.n }) : null
    }
    case 'dlink': {
      const id = pickId(lids, c.i)
      return id ? opDelete([], [id]) : null
    }
    case 'move': {
      const id = pickId(eids, c.i)
      return id ? opMove([{ id, x: c.x, y: c.y }]) : null
    }
  }
}

describe('deshacer y rehacer (F1-11)', () => {
  it('N operaciones aleatorias, deshacer N y rehacer N dejan el mismo estado en cada paso', async () => {
    await fc.assert(
      fc.asyncProperty(fc.array(cmd, { minLength: 1, maxLength: 25 }), async (cmds) => {
        const { engine, server } = await setup([entity('s1'), entity('s2', { type_id: 'rastro.Person' })])
        const snaps = [snapshot(engine)]
        let n = 0
        for (const c of cmds) {
          const body = toOp(engine, c, n++)
          const depth = engine.undoDepth
          if (!body || !engine.submit([body])) continue
          await engine.drain()
          const s = snapshot(engine)
          // el cliente y el servidor coinciden tras cada confirmación
          expect(s.ents).toEqual([...server.entities.values()].sort((a, b) => a.id.localeCompare(b.id)))
          expect(s.links).toEqual([...server.links.values()].sort((a, b) => a.id.localeCompare(b.id)))
          if (engine.undoDepth > depth) snaps.push(s)
        }
        const total = snaps.length - 1
        expect(engine.undoDepth).toBe(total)
        for (let k = 1; k <= total; k++) {
          await engine.undo()
          expect(snapshot(engine)).toEqual(snaps[total - k])
        }
        expect(engine.canUndo).toBe(false)
        for (let k = 1; k <= total; k++) {
          await engine.redo()
          expect(snapshot(engine)).toEqual(snaps[k])
        }
        expect(engine.canRedo).toBe(false)
        expect(snapshot(engine).ents).toEqual([...server.entities.values()].sort((a, b) => a.id.localeCompare(b.id)))
      }),
      { numRuns: 60 },
    )
  })
})
