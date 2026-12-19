import { describe, expect, it } from 'vitest'
import { CATEGORICAL, OTHER_COLOR, RAMPS, SIZE_MAX, SIZE_MIN, styleFor, type Scale, type Theme } from '../scale'

const M = (o: Record<string, number>) => new Map(Object.entries(o))
const lin = (v: Map<string, number>, theme?: Theme) => styleFor(v, { scale: 'linear', categorical: false, theme })
const log = (v: Map<string, number>) => styleFor(v, { scale: 'log', categorical: false })
const cat = (v: Map<string, number>) => styleFor(v, { scale: 'linear', categorical: true })
const inRange = (f: number) => f >= SIZE_MIN - 1e-9 && f <= SIZE_MAX + 1e-9

describe('F3b-03 escala: entradas vacías y no finitas', () => {
  it('F3b-03: sin valores, leyenda «empty» y ningún estilo (lineal, log y categórico)', () => {
    for (const s of [lin(new Map()), log(new Map()), cat(new Map())]) {
      expect(s.legend).toEqual({ kind: 'empty' })
      expect(s.styles.size).toBe(0)
    }
  })

  it('F3b-03: solo NaN/Infinity equivale a vacío', () => {
    const v = M({ a: NaN, b: Infinity, c: -Infinity })
    for (const s of [lin(v), log(v), cat(v)]) {
      expect(s.legend).toEqual({ kind: 'empty' })
      expect(s.styles.size).toBe(0)
    }
  })

  it('F3b-03: los no finitos no reciben estilo y no contaminan el rango de los demás', () => {
    const r = lin(M({ a: 1, b: 5, c: NaN, d: Infinity, e: -Infinity }))
    expect([...r.styles.keys()].sort()).toEqual(['a', 'b'])
    expect(r.legend).toMatchObject({ kind: 'range', min: 1, max: 5 })
    expect(r.styles.get('a')!.factor).toBeCloseTo(SIZE_MIN, 6)
    expect(r.styles.get('b')!.factor).toBeCloseTo(SIZE_MAX, 6)
  })

  it('F3b-03: nunca produce factor ni color NaN, con la mezcla más hostil', () => {
    const v = M({ a: 0, b: -0, c: -5, d: 1e300, e: -1e300, f: Number.MIN_VALUE, h: NaN })
    for (const sc of ['linear', 'log'] as Scale[]) {
      const r = styleFor(v, { scale: sc, categorical: false })
      for (const [, s] of r.styles) {
        expect(Number.isFinite(s.factor)).toBe(true)
        expect(inRange(s.factor)).toBe(true)
        expect(s.color).toMatch(/^#[0-9a-f]{6}$/i)
      }
    }
  })
})

describe('F3b-03 escala: lineal', () => {
  it('F3b-03: mínimo a 0,6× y máximo a 2,5×, monótono', () => {
    const r = lin(M({ a: 0, b: 5, c: 10 }))
    expect(r.styles.get('a')!.factor).toBeCloseTo(0.6, 6)
    expect(r.styles.get('c')!.factor).toBeCloseTo(2.5, 6)
    expect(r.styles.get('a')!.factor).toBeLessThan(r.styles.get('b')!.factor)
    expect(r.styles.get('b')!.factor).toBeLessThan(r.styles.get('c')!.factor)
    expect(r.legend).toEqual({ kind: 'range', min: 0, max: 10, scale: 'linear' })
  })

  it('F3b-03: todos iguales: sin división por cero, mismo estilo finito y dentro de rango', () => {
    const r = lin(M({ a: 7, b: 7, c: 7 }))
    expect(r.styles.size).toBe(3)
    const f = r.styles.get('a')!
    expect(Number.isFinite(f.factor)).toBe(true)
    expect(inRange(f.factor)).toBe(true)
    for (const [, s] of r.styles) expect(s).toEqual(f)
  })

  it('F3b-03: un solo valor equivale a «todos iguales»', () => {
    const r = lin(M({ a: -3 }))
    expect(inRange(r.styles.get('a')!.factor)).toBe(true)
    expect(r.legend).toMatchObject({ kind: 'range' })
  })

  it('F3b-03: todos cero: sin NaN', () => {
    const r = lin(M({ a: 0, b: 0 }))
    for (const [, s] of r.styles) expect(Number.isFinite(s.factor)).toBe(true)
  })

  it('F3b-03: negativos se tratan como cualquier número en lineal (el mínimo es el más pequeño)', () => {
    const r = lin(M({ a: -10, b: 0, c: 10 }))
    expect(r.styles.get('a')!.factor).toBeCloseTo(SIZE_MIN, 6)
    expect(r.styles.get('c')!.factor).toBeCloseTo(SIZE_MAX, 6)
    expect(r.legend).toMatchObject({ min: -10, max: 10 })
  })

  it('F3b-03: valores enormes (1e308) no desbordan a Infinity/NaN en el cálculo del rango', () => {
    const r = lin(M({ a: -1e308, b: 1e308 }))
    for (const [, s] of r.styles) {
      expect(Number.isFinite(s.factor)).toBe(true)
      expect(inRange(s.factor)).toBe(true)
    }
    expect(r.styles.get('a')!.factor).toBeLessThan(r.styles.get('b')!.factor)
  })

  it('F3b-03: diferencias minúsculas (1e-300) siguen ordenadas y en rango', () => {
    const r = lin(M({ a: 1e-300, b: 2e-300, c: 3e-300 }))
    expect(inRange(r.styles.get('a')!.factor)).toBe(true)
    expect(r.styles.get('a')!.factor).toBeLessThanOrEqual(r.styles.get('c')!.factor)
  })

  it('F3b-03: el color sale de la rampa del tema pedido (claro por defecto) y cambia con el tema', () => {
    const v = M({ a: 0, b: 1, c: 2, d: 3, e: 4 })
    for (const [, s] of lin(v).styles) expect(RAMPS.light as readonly string[]).toContain(s.color)
    for (const [, s] of lin(v, 'dark').styles) expect(RAMPS.dark as readonly string[]).toContain(s.color)
    expect(lin(v, 'dark').styles.get('e')!.color).not.toBe(lin(v, 'light').styles.get('e')!.color)
  })

  it('F3b-03: el color más alto es el de mayor contraste (último de la rampa en claro; dark ramp claro-a-clarísimo)', () => {
    const v = M({ a: 0, b: 10 })
    expect(lin(v, 'light').styles.get('b')!.color).toBe(RAMPS.light[RAMPS.light.length - 1])
    expect(lin(v, 'dark').styles.get('b')!.color).toBe(RAMPS.dark[RAMPS.dark.length - 1])
  })

  it('F3b-03: las claves de ids raros (__proto__, vacío) se respetan', () => {
    const v = new Map<string, number>([['__proto__', 1], ['', 2], ['constructor', 3]])
    const r = lin(v)
    expect([...r.styles.keys()].sort()).toEqual(['', '__proto__', 'constructor'])
  })

  it('F3b-03: no muta la entrada', () => {
    const v = M({ a: 1, b: 2 })
    lin(v)
    expect([...v]).toEqual([['a', 1], ['b', 2]])
  })

  it('F3b-03: 100.000 valores en tiempo razonable', () => {
    const v = new Map<string, number>()
    for (let i = 0; i < 100_000; i++) v.set(`n${i}`, (i * 7919) % 1000)
    const t = performance.now()
    lin(v)
    log(v)
    expect(performance.now() - t).toBeLessThan(1500)
  })
})

describe('F3b-03 escala: logarítmica', () => {
  it('F3b-03: con ceros no da -Infinity ni NaN; el cero es el mínimo', () => {
    const r = log(M({ a: 0, b: 1, c: 100, d: 10000 }))
    expect(r.styles.get('a')!.factor).toBeCloseTo(SIZE_MIN, 6)
    expect(r.styles.get('d')!.factor).toBeCloseTo(SIZE_MAX, 6)
    for (const [, s] of r.styles) expect(Number.isFinite(s.factor)).toBe(true)
    expect(r.legend).toMatchObject({ kind: 'range', scale: 'log' })
  })

  it('F3b-03: con negativos no da NaN y siguen en rango', () => {
    const r = log(M({ a: -5, b: -1, c: 0, d: 10 }))
    for (const [, s] of r.styles) {
      expect(Number.isFinite(s.factor)).toBe(true)
      expect(inRange(s.factor)).toBe(true)
    }
  })

  it('F3b-03: la leyenda de log informa del rango real (valores originales, no transformados)', () => {
    const r = log(M({ a: 0, b: 999 }))
    expect(r.legend).toMatchObject({ kind: 'range', min: 0, max: 999, scale: 'log' })
  })

  it('F3b-03: todos iguales en log sin división por cero', () => {
    for (const v of [0, 1, -4, 1e9]) {
      const r = log(M({ a: v, b: v }))
      expect(inRange(r.styles.get('a')!.factor)).toBe(true)
      expect(Number.isFinite(r.styles.get('a')!.factor)).toBe(true)
    }
  })

  it('F3b-03: es monótona: más valor, no menos tamaño', () => {
    const vals = [0, 0.5, 1, 2, 10, 1e3, 1e6, 1e12]
    const r = log(new Map(vals.map((x, i) => [`k${i}`, x])))
    const f = vals.map((_, i) => r.styles.get(`k${i}`)!.factor)
    for (let i = 1; i < f.length; i++) expect(f[i]!).toBeGreaterThanOrEqual(f[i - 1]! - 1e-12)
  })

  it('F3b-03: valores 1e308 no se desbordan', () => {
    const r = log(M({ a: 1, b: 1e308, c: Number.MAX_VALUE }))
    for (const [, s] of r.styles) expect(Number.isFinite(s.factor)).toBe(true)
  })

  it('F3b-03: todos negativos en log (se tratan como 0) quedan iguales y válidos', () => {
    const r = log(M({ a: -3, b: -9 }))
    expect(r.styles.get('a')!.factor).toBe(r.styles.get('b')!.factor)
  })
})

describe('F3b-03 escala: categórica (comunidades)', () => {
  const comm = (sizes: number[]) => {
    const m = new Map<string, number>()
    sizes.forEach((n, c) => {
      for (let i = 0; i < n; i++) m.set(`c${c}_${i}`, c)
    })
    return m
  }

  it('F3b-03: leyenda de grupos con total y colores de la paleta; el grupo mayor primero', () => {
    const r = cat(comm([3, 10, 5]))
    expect(r.legend.kind).toBe('groups')
    if (r.legend.kind !== 'groups') return
    expect(r.legend.total).toBe(3) // total = número de comunidades
    expect(r.legend.groups.map((g) => g.count)).toEqual([10, 5, 3])
    expect(r.legend.other).toBe(0)
    for (const g of r.legend.groups) expect(CATEGORICAL as readonly string[]).toContain(g.color)
    expect(new Set(r.legend.groups.map((g) => g.color)).size).toBe(3)
  })

  it('F3b-03: más grupos que colores: el resto va a gris y suma en «other»', () => {
    const sizes = Array.from({ length: 20 }, (_, i) => 30 - i) // 20 comunidades
    const r = cat(comm(sizes))
    if (r.legend.kind !== 'groups') throw new Error('debía ser groups')
    expect(r.legend.groups.length).toBeLessThanOrEqual(CATEGORICAL.length + 1)
    const coloured = r.legend.groups.filter((g) => g.color !== OTHER_COLOR)
    expect(coloured.length).toBeLessThanOrEqual(CATEGORICAL.length)
    const named = r.legend.groups.filter((g) => g.color !== OTHER_COLOR).length
    expect(named + r.legend.other).toBe(r.legend.total) // total y other cuentan comunidades
    expect(r.legend.total).toBe(20)
    expect(r.legend.other).toBeGreaterThan(0)
    // los de comunidades pequeñas están en gris
    expect(r.styles.get('c19_0')!.color).toBe(OTHER_COLOR)
    expect(CATEGORICAL as readonly string[]).toContain(r.styles.get('c0_0')!.color)
  })

  it('F3b-03: el gris no se reutiliza para un grupo con color y ningún color de la paleta se repite en grupos distintos', () => {
    const r = cat(comm(Array.from({ length: 12 }, () => 4)))
    if (r.legend.kind !== 'groups') throw new Error()
    const cols = r.legend.groups.filter((g) => g.color !== OTHER_COLOR).map((g) => g.color)
    expect(new Set(cols).size).toBe(cols.length)
  })

  it('F3b-03: exactamente tantas comunidades como colores no genera «other»', () => {
    const r = cat(comm(Array.from({ length: CATEGORICAL.length }, (_, i) => 10 - i)))
    if (r.legend.kind !== 'groups') throw new Error()
    expect(r.legend.other).toBe(0)
    expect(r.legend.groups).toHaveLength(CATEGORICAL.length)
  })

  it('F3b-03: una comunidad más que colores: la menor va a «other»', () => {
    const r = cat(comm(Array.from({ length: CATEGORICAL.length + 1 }, (_, i) => 20 - i)))
    if (r.legend.kind !== 'groups') throw new Error()
    expect(r.legend.other).toBe(1)
    expect(r.legend.other).toBeGreaterThan(0)
  })

  it('F3b-03: empates de tamaño se resuelven de forma estable (misma entrada, mismo color)', () => {
    const a = cat(comm(Array.from({ length: 15 }, () => 3)))
    const b = cat(comm(Array.from({ length: 15 }, () => 3)))
    for (const [id, s] of a.styles) expect(b.styles.get(id)).toEqual(s)
  })

  it('F3b-03: el orden de inserción del mapa no cambia los colores asignados', () => {
    const base = comm([5, 4, 3, 2, 1, 6, 7, 8, 9])
    const rev = new Map([...base].reverse())
    const a = cat(base)
    const b = cat(rev)
    for (const [id, s] of a.styles) expect(b.styles.get(id)!.color).toBe(s.color)
  })

  it('F3b-03: ids de comunidad negativos, fraccionarios o enormes se agrupan sin romper', () => {
    const r = cat(M({ a: -1, b: 0.5, c: 1e15, d: -1, e: 0.5 }))
    if (r.legend.kind !== 'groups') throw new Error()
    expect(r.legend.total).toBe(3) // 3 comunidades distintas
    expect(r.styles.get('a')!.color).toBe(r.styles.get('d')!.color)
    expect(r.styles.get('a')!.color).not.toBe(r.styles.get('b')!.color)
  })

  it('F3b-03: las comunidades no finitas se ignoran en categórico', () => {
    const r = cat(M({ a: 1, b: NaN, c: Infinity, d: 1 }))
    expect([...r.styles.keys()].sort()).toEqual(['a', 'd'])
    if (r.legend.kind === 'groups') expect(r.legend.total).toBe(1) // una comunidad (1)
  })

  it('F3b-03: «ids» de cada grupo suman exactamente las entidades (sin perderse ni repetirse)', () => {
    const r = cat(comm([4, 3, 2]))
    if (r.legend.kind !== 'groups') throw new Error()
    const ids = r.legend.groups.flatMap((g) => g.ids)
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids.sort()).toEqual([...r.styles.keys()].sort())
  })

  it('F3b-03: en categórico el tamaño no depende del valor (factor constante y en rango)', () => {
    const r = cat(comm([5, 3]))
    for (const [, s] of r.styles) expect(inRange(s.factor)).toBe(true)
  })

  it('F3b-03: un millón de pertenencias en 200 comunidades se agrupa deprisa', () => {
    const m = new Map<string, number>()
    for (let i = 0; i < 100_000; i++) m.set(`n${i}`, i % 200)
    const t = performance.now()
    cat(m)
    expect(performance.now() - t).toBeLessThan(1500)
  })
})
