import { describe, expect, it } from 'vitest'
import { gridPositions } from './detect'
import { avoidOverlap } from './placement'

describe('rejilla de pegado sin tapar nodos existentes', () => {
  // Visto en la verificación de F1: un dominio en (0, 0) y un pegado centrado en (0, 0) dejaban una
  // IP encima del dominio, con su icono y su etiqueta tapando los del dominio.
  const near = (a: { x: number; y: number }, b: { x: number; y: number }, d: number) => Math.hypot(a.x - b.x, a.y - b.y) < d

  it('sin nodos cerca deja la rejilla donde estaba', () => {
    const grid = gridPositions(4, 0, 0)
    expect(avoidOverlap(grid, [{ x: 5000, y: 5000 }], 120)).toEqual(grid)
  })

  it('si un punto cae sobre un nodo existente, desplaza la rejilla entera hasta dejarla libre', () => {
    const existing = [{ x: 0, y: 0 }, { x: 60, y: 60 }, { x: -200, y: 130 }]
    const grid = gridPositions(9, 0, 0)
    const out = avoidOverlap(grid, existing, 120)
    expect(out).toHaveLength(9)
    for (const p of out) for (const e of existing) expect(near(p, e, 60)).toBe(false)
    // se mueve como bloque: las separaciones internas no cambian
    expect(out[1]!.x - out[0]!.x).toBe(grid[1]!.x - grid[0]!.x)
  })

  it('con muchos nodos existentes sigue terminando y devuelve puntos libres', () => {
    const existing = gridPositions(2500, 0, 0, 60)
    const out = avoidOverlap(gridPositions(100, 0, 0), existing, 120)
    for (const p of out) for (const e of existing) expect(near(p, e, 60)).toBe(false)
  })
})

describe('el pegado queda cerca del centro', () => {
  const near = (a: { x: number; y: number }, b: { x: number; y: number }, d: number) => Math.hypot(a.x - b.x, a.y - b.y) < d

  it('con un solo nodo en el centro, se aparta lo mínimo', () => {
    const grid = gridPositions(1, 0, 0)
    const [p] = avoidOverlap(grid, [{ x: 0, y: 0 }], 120)
    expect(Math.hypot(p!.x, p!.y)).toBeLessThanOrEqual(60)
    expect(near(p!, { x: 0, y: 0 }, 60)).toBe(false)
  })

  it('no se va hacia abajo si el hueco más cercano está arriba', () => {
    // una banda ocupada de y = 0 a 3.000 hacia abajo: lo libre más cerca está encima
    const existing = []
    for (let x = -600; x <= 600; x += 40) for (let y = 0; y <= 3000; y += 40) existing.push({ x, y })
    const out = avoidOverlap(gridPositions(4, 0, 0), existing, 120)
    expect(Math.max(...out.map((p) => p.y))).toBeLessThan(0)
  })

  it('sin hueco en los anillos, va debajo de todo y queda libre', () => {
    const existing = gridPositions(40_000, 0, 0, 40)
    const out = avoidOverlap(gridPositions(9, 0, 0), existing, 120)
    const maxY = Math.max(...existing.map((p) => p.y))
    for (const p of out) expect(p.y).toBeGreaterThan(maxY)
  })

  it('ignora posiciones no finitas', () => {
    const grid = gridPositions(2, 0, 0)
    expect(avoidOverlap(grid, [{ x: Number.NaN, y: 0 }], 120)).toEqual(grid)
  })
})
