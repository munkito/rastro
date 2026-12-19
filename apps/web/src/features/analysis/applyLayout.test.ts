import { describe, expect, it } from 'vitest'
import { GraphModel } from '../graph/sync/model'
import type { Entity, Link } from '../graph/sync/types'
import { layoutInput, MOVES_PER_OP, moveBodies } from './applyLayout'

const ent = (id: string, over: Partial<Entity> = {}) =>
  ({ id, type_id: 'rastro.Domain', value: id, properties: {}, display_overrides: {}, weight: 0, bookmark: null, note: '', overlays: [], pinned: false, x: 0, y: 0, ...over }) as Entity
const link = (id: string, s: string, t: string) => ({ id, source_id: s, target_id: t, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 }) as Link

describe('aplicar un layout (F3a-07)', () => {
  const m = new GraphModel()
  m.load([ent('a'), ent('b'), ent('c'), ent('h')], [link('ab', 'a', 'b'), link('bc', 'b', 'c'), link('ah', 'a', 'h')])
  it('sobre la selección solo entran esas entidades y los enlaces entre ellas', () => {
    const { nodes, edges } = layoutInput(m, ['a', 'b'], new Set())
    expect(nodes.map((n) => n.id).sort()).toEqual(['a', 'b'])
    expect(edges).toEqual([{ source: 'a', target: 'b' }])
  })
  it('las ocultas no se distribuyen', () => {
    const { nodes, edges } = layoutInput(m, null, new Set(['h']))
    expect(nodes.map((n) => n.id).sort()).toEqual(['a', 'b', 'c'])
    expect(edges.some((e) => e.target === 'h')).toBe(false)
  })
  it('se parte en operaciones de 5.000 posiciones como mucho', () => {
    const nodes = Array.from({ length: MOVES_PER_OP * 2 + 1 }, (_, i) => ({ id: `n${i}`, x: 0, y: 0, type: 't', value: '', pinned: false }))
    const pos = new Map(nodes.map((n) => [n.id, { x: 1, y: 1 }]))
    const bodies = moveBodies(nodes, pos)
    expect(bodies.map((b) => (b.type === 'move' ? b.payload.positions.length : 0))).toEqual([MOVES_PER_OP, MOVES_PER_OP, 1])
  })
  it('sin cambios no hay operaciones', () => {
    expect(moveBodies([{ id: 'a', x: 0, y: 0, type: 't', value: '', pinned: false }], new Map([['a', { x: 0, y: 0 }]]))).toEqual([])
  })
})
