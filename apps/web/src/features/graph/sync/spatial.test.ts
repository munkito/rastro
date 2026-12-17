import { describe, expect, it } from 'vitest'
import { SpatialGrid } from './spatial'

const pts = Array.from({ length: 2000 }, (_, i) => ({ id: `n${i}`, x: (i * 37) % 101, y: (i * 53) % 97 }))

describe('SpatialGrid', () => {
  it('coincide con el recorrido completo en rectángulos', () => {
    const g = new SpatialGrid(pts)
    for (const [a, b, c, d] of [[0, 0, 10, 10], [50, 20, 20, 80], [-5, -5, 200, 200], [300, 300, 400, 400]] as const) {
      const lx = Math.min(a, c)
      const hx = Math.max(a, c)
      const ly = Math.min(b, d)
      const hy = Math.max(b, d)
      const want = pts.filter((p) => p.x >= lx && p.x <= hx && p.y >= ly && p.y <= hy).map((p) => p.id).sort()
      expect(g.queryRect(a, b, c, d).sort()).toEqual(want)
    }
  })
  it('selecciona dentro de un polígono (triángulo)', () => {
    const g = new SpatialGrid(pts)
    const got = g.queryPolygon([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 0, y: 100 }])
    expect(got.length).toBeGreaterThan(0)
    for (const id of got) {
      const p = pts.find((q) => q.id === id)!
      expect(p.x + p.y).toBeLessThanOrEqual(100)
    }
  })
  it('aguanta un conjunto vacío y puntos alineados', () => {
    expect(new SpatialGrid([]).queryRect(-1, -1, 1, 1)).toEqual([])
    const line = new SpatialGrid([{ id: 'a', x: 1, y: 5 }, { id: 'b', x: 2, y: 5 }])
    expect(line.queryRect(0, 0, 3, 10).sort()).toEqual(['a', 'b'])
  })
})
