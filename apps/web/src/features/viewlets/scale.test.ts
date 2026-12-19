import { describe, expect, it } from 'vitest'
import { CATEGORICAL, OTHER_COLOR, RAMPS, SIZE_MAX, SIZE_MIN, styleFor } from './scale'

const RAMP = RAMPS.light

const vals = (o: Record<string, number>) => new Map(Object.entries(o))

describe('escala continua', () => {
  it('lineal: el menor al tamaño mínimo y el mayor al máximo, con la rampa en sus extremos', () => {
    const r = styleFor(vals({ a: 0, b: 5, c: 10 }), { scale: 'linear', categorical: false })
    expect(r.styles.get('a')).toEqual({ factor: SIZE_MIN, color: RAMP[0] })
    expect(r.styles.get('c')).toEqual({ factor: SIZE_MAX, color: RAMP[RAMP.length - 1] })
    expect(r.styles.get('b')!.factor).toBeCloseTo((SIZE_MIN + SIZE_MAX) / 2, 5)
    expect(r.legend).toEqual({ kind: 'range', min: 0, max: 10, scale: 'linear' })
  })
  it('logarítmica: separa los pequeños de los grandes', () => {
    // log10(1 + v): 0, 9 y 99 quedan a 0, 1 y 2
    const r = styleFor(vals({ a: 0, b: 9, c: 99 }), { scale: 'log', categorical: false })
    expect(r.styles.get('b')!.factor).toBeCloseTo((SIZE_MIN + SIZE_MAX) / 2, 5)
  })
  it('logarítmica con ceros y negativos no rompe', () => {
    const r = styleFor(vals({ a: -5, b: 0, c: 100 }), { scale: 'log', categorical: false })
    for (const s of r.styles.values()) expect(Number.isFinite(s.factor)).toBe(true)
    expect(r.styles.get('c')!.factor).toBe(SIZE_MAX)
  })
  it('todos iguales: tamaño normal y color medio', () => {
    const r = styleFor(vals({ a: 3, b: 3 }), { scale: 'linear', categorical: false })
    expect(r.styles.get('a')!.factor).toBe(1)
  })
  it('valores no numéricos o infinitos quedan sin estilo (aspecto normal)', () => {
    const r = styleFor(vals({ a: Number.NaN, b: Infinity, c: 1, d: 2 }), { scale: 'linear', categorical: false })
    expect(r.styles.has('a')).toBe(false)
    expect(r.styles.has('b')).toBe(false)
    expect(r.styles.size).toBe(2)
  })
  it('sin valores, leyenda vacía', () => {
    expect(styleFor(new Map(), { scale: 'linear', categorical: false }).legend).toEqual({ kind: 'empty' })
  })
})

describe('categorías (comunidades)', () => {
  it('las mayores llevan color de la paleta; las demás, gris', () => {
    const o: Record<string, number> = {}
    // comunidad k con 20-k miembros: la 0 es la mayor
    for (let k = 0; k < 10; k++) for (let i = 0; i < 20 - k; i++) o[`n${k}_${i}`] = k
    const r = styleFor(vals(o), { scale: 'linear', categorical: true })
    expect(r.styles.get('n0_0')!.color).toBe(CATEGORICAL[0])
    expect(r.styles.get('n6_0')!.color).toBe(CATEGORICAL[6])
    expect(r.styles.get('n7_0')!.color).toBe(OTHER_COLOR)
    expect(r.styles.get('n0_0')!.factor).toBe(1)
    expect(r.legend).toMatchObject({ kind: 'groups', total: 10, other: 3 })
    if (r.legend.kind === 'groups') expect(r.legend.groups[0]).toMatchObject({ color: CATEGORICAL[0], count: 20 })
    if (r.legend.kind === 'groups') expect(r.legend.groups[0]!.ids).toHaveLength(20)
  })
})

describe('rampa por tema', () => {
  it('en oscuro el valor alto es el más claro; en claro, el más oscuro', () => {
    const v = vals({ a: 0, b: 10 })
    expect(styleFor(v, { scale: 'linear', categorical: false, theme: 'dark' }).styles.get('b')!.color).toBe(RAMPS.dark[RAMPS.dark.length - 1])
    expect(styleFor(v, { scale: 'linear', categorical: false, theme: 'light' }).styles.get('b')!.color).toBe(RAMPS.light[RAMPS.light.length - 1])
  })
})
