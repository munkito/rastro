import { describe, expect, it } from 'vitest'
import { blockByType, boxWidth, centroid, changedPositions, circular, SPACING, type LayoutNode } from './layouts'

const N = (id: string, over: Partial<LayoutNode> = {}): LayoutNode => ({ id, x: 0, y: 0, type: 't', value: id, pinned: false, ...over })

describe('layouts geométricos (F3a-07)', () => {
  it('circular: todos a la misma distancia del centro, sin solaparse, con el centro de antes', () => {
    const ns = Array.from({ length: 30 }, (_, i) => N(`n${i}`, { x: i * 10, y: 5 }))
    const pos = circular(ns)
    const c = centroid(pos.values())
    const before = centroid(ns)
    expect(c.x).toBeCloseTo(before.x)
    expect(c.y).toBeCloseTo(before.y)
    const d = [...pos.values()].map((p) => Math.hypot(p.x - c.x, p.y - c.y))
    for (const x of d) expect(x).toBeCloseTo(d[0]!)
    const pts = [...pos.values()]
    for (let i = 0; i < pts.length; i++)
      for (let j = i + 1; j < pts.length; j++) expect(Math.hypot(pts[i]!.x - pts[j]!.x, pts[i]!.y - pts[j]!.y)).toBeGreaterThan(SPACING * 0.9)
  })
  it('las fijadas no reciben posición', () => {
    const pos = circular([N('a'), N('b', { pinned: true }), N('c')])
    expect(pos.has('b')).toBe(false)
    expect(blockByType([N('a', { pinned: true })]).size).toBe(0)
  })
  it('vacío y un solo nodo no fallan', () => {
    expect(circular([]).size).toBe(0)
    expect(circular([N('a', { x: 3, y: 4 })]).get('a')).toEqual({ x: 3, y: 4 })
  })
  it('en bloque: cada tipo junto y sin mezclarse con otro', () => {
    const ns = [...Array.from({ length: 9 }, (_, i) => N(`d${i}`, { type: 'Domain' })), ...Array.from({ length: 4 }, (_, i) => N(`i${i}`, { type: 'IP' }))]
    const pos = blockByType(ns)
    const box = (pre: string) => {
      const ps = [...pos].filter(([id]) => id.startsWith(pre)).map(([, p]) => p)
      return { x0: Math.min(...ps.map((p) => p.x)), x1: Math.max(...ps.map((p) => p.x)), y0: Math.min(...ps.map((p) => p.y)), y1: Math.max(...ps.map((p) => p.y)) }
    }
    const d = box('d')
    const i = box('i')
    const overlap = d.x0 <= i.x1 && i.x0 <= d.x1 && d.y0 <= i.y1 && i.y0 <= d.y1
    expect(overlap).toBe(false)
    expect(pos.size).toBe(13)
  })
  it('changedPositions ignora fijadas, valores no finitos y movimientos de menos de medio px', () => {
    const ns = [N('a'), N('b', { pinned: true }), N('c'), N('d')]
    const pos = new Map([
      ['a', { x: 10, y: 0 }],
      ['b', { x: 10, y: 0 }],
      ['c', { x: 0.2, y: 0 }],
      ['d', { x: NaN, y: 0 }],
    ])
    expect(changedPositions(ns, pos)).toEqual([{ id: 'a', x: 10, y: 0 }])
  })
  it('en bloque y en círculo, los vecinos de fila no pisan la etiqueta del anterior', () => {
    const ns = Array.from({ length: 9 }, (_, i) => ({ id: `n${i}`, x: 0, y: 0, type: 'T', value: `servidor-${i}.ejemplo-largo.com`, pinned: false }))
    const need = boxWidth(ns[0]!.value)
    const b = blockByType(ns)
    const rows = new Map<number, number[]>()
    for (const p of b.values()) rows.set(Math.round(p.y), [...(rows.get(Math.round(p.y)) ?? []), p.x])
    for (const xs of rows.values()) {
      xs.sort((a, c) => a - c)
      for (let i = 1; i < xs.length; i++) expect(xs[i]! - xs[i - 1]!).toBeGreaterThanOrEqual(need)
    }
    const c = [...circular(ns).values()]
    const r = Math.hypot(c[0]!.x - c[1]!.x, c[0]!.y - c[1]!.y)
    expect(r).toBeGreaterThanOrEqual(need * 0.95)
  })
})
