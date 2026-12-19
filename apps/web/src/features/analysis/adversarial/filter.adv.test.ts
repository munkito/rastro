import { describe, expect, it } from 'vitest'
import { compileFilter, matchIds, norm, searchGraph } from '../filter'
import type { Cond, Filter, FilterEntity, PropOp } from '../filter'

const E = (id: string, over: Partial<FilterEntity> = {}): FilterEntity => ({
  id, type_id: 'rastro.Domain', value: id, properties: {}, bookmark: null, weight: 0, ...over,
})
const run = (f: Filter, ents: FilterEntity[]) => {
  const c = compileFilter(f)
  if (!c.ok) throw new Error('no compila: ' + JSON.stringify(c.error))
  return matchIds(ents, c.test).sort()
}
const one = (cond: Cond, ents: FilterEntity[], mode: 'and' | 'or' = 'and') => run({ mode, conds: [cond] }, ents)
const prop = (op: PropOp, name: string, value: string, value2?: string): Cond =>
  ({ kind: 'prop', name, op, value, value2 }) as Cond

describe('F3a-05 filtros: regex', () => {
  it('F3a-05: regex de exactamente 200 caracteres se acepta', () => {
    const c = compileFilter({ mode: 'and', conds: [prop('regex', 'value', 'a'.repeat(200))] })
    expect(c.ok).toBe(true)
  })

  it('F3a-05: regex de 201 caracteres se rechaza con regex_long y el índice de la condición', () => {
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'type', types: [] }, prop('regex', 'value', 'a'.repeat(201))] })
    expect(c).toEqual({ ok: false, error: { index: 1, code: 'regex_long' } })
  })

  it('F3a-05: regex inválida se rechaza con regex_invalid', () => {
    for (const p of ['(', '[a-', '*a', '(?<n', '\\', 'a{2,1}']) {
      const c = compileFilter({ mode: 'and', conds: [prop('regex', 'value', p)] })
      expect(c, p).toEqual({ ok: false, error: { index: 0, code: 'regex_invalid' } })
    }
  })

  it('F3a-05: una regex inválida no se aplica ni siquiera en modo OR con otra condición válida', () => {
    const c = compileFilter({ mode: 'or', conds: [{ kind: 'type', types: ['rastro.Domain'] }, prop('regex', 'value', '(')] })
    expect(c.ok).toBe(false)
  })

  it('F3a-05: regex catastrófica (a+)+$ contra texto largo no cuelga (<2 s)', () => {
    const c = compileFilter({ mode: 'and', conds: [prop('regex', 'value', '(a+)+$')] })
    expect(c.ok).toBe(true)
    if (!c.ok) return
    const ents = Array.from({ length: 20 }, (_, i) => E(`e${i}`, { value: 'a'.repeat(5000) + '!' }))
    const t = performance.now()
    matchIds(ents, c.test)
    expect(performance.now() - t).toBeLessThan(2000)
  })

  it('F3a-05: regex catastrófica sobre propiedad de 100.000 caracteres tampoco cuelga', () => {
    const c = compileFilter({ mode: 'and', conds: [prop('regex', 'x', '(a|aa)+$')] })
    if (!c.ok) return
    const t = performance.now()
    c.test(E('e', { properties: { x: 'a'.repeat(100_000) + 'b' } }))
    expect(performance.now() - t).toBeLessThan(2000)
  })

  it('F3a-05: regex casa el texto tal cual y no confunde cadenas distintas', () => {
    expect(one(prop('regex', 'value', '^cafe$'), [E('a', { value: 'cafe' }), E('b', { value: 'cafes' }), E('c', { value: 'xcafe' })])).toEqual(['a'])
  })

  it('F3a-05: regex contra propiedad que falta o es nula no lanza', () => {
    const ents = [E('a'), E('b', { properties: { x: null } }), E('c', { properties: { x: undefined } }), E('d', { properties: { x: { y: 1 } } })]
    expect(() => one(prop('regex', 'x', '.*'), ents)).not.toThrow()
  })
})

describe('F3a-05 filtros: propiedades', () => {
  it('F3a-05: = y ≠ sin distinguir mayúsculas ni acentos', () => {
    const ents = [E('a', { value: 'Café' }), E('b', { value: 'CAFE' }), E('c', { value: 'te' })]
    expect(one(prop('eq', 'value', 'cafe'), ents)).toEqual(['a', 'b'])
    expect(one(prop('ne', 'value', 'cafe'), ents)).toEqual(['c'])
  })

  it('F3a-05: contiene con acentos y mayúsculas', () => {
    expect(one(prop('contains', 'value', 'ÁRB'), [E('a', { value: 'El Árbol' }), E('b', { value: 'arbusto' }), E('c', { value: 'roble' })])).toEqual(['a', 'b'])
    expect(one(prop('contains', 'value', ''), [E('a', { value: 'x' })]).length).toBeLessThanOrEqual(1)
  })

  it('F3a-05: propiedades llamadas __proto__, constructor y toString no leen del prototipo', () => {
    const ents = [E('a'), E('b', { properties: { constructor: 'x' } })]
    for (const name of ['__proto__', 'constructor', 'toString', 'hasOwnProperty', 'valueOf']) {
      expect(() => one(prop('contains', name, 'function'), ents)).not.toThrow()
      expect(one(prop('contains', name, 'function'), [E('z')]), name).toEqual([])
      expect(one(prop('regex', name, 'object'), [E('z')]), name).toEqual([])
    }
    expect(one(prop('eq', 'constructor', 'x'), ents)).toEqual(['b'])
  })

  it('F3a-05: propiedad ausente no casa con = ni contiene; con ≠ no revienta', () => {
    const ents = [E('a'), E('b', { properties: { p: 'v' } })]
    expect(one(prop('eq', 'p', 'v'), ents)).toEqual(['b'])
    expect(one(prop('contains', 'p', 'v'), ents)).toEqual(['b'])
    expect(() => one(prop('ne', 'p', 'v'), ents)).not.toThrow()
  })

  it('F3a-05: > y < con números reales, incluidos negativos y decimales', () => {
    const ents = [E('a', { properties: { n: 5 } }), E('b', { properties: { n: '5.5' } }), E('c', { properties: { n: -3 } }), E('d', { properties: { n: 10 } })]
    expect(one(prop('gt', 'n', '5'), ents)).toEqual(['b', 'd'])
    expect(one(prop('lt', 'n', '5'), ents)).toEqual(['c'])
  })

  it('F3a-05: > con comparación numérica y no de texto (9 < 10)', () => {
    const ents = [E('a', { properties: { n: '9' } }), E('b', { properties: { n: '10' } })]
    expect(one(prop('gt', 'n', '9'), ents)).toEqual(['b'])
  })

  it('F3a-05: > con valor de filtro no numérico da number_invalid (o ningún resultado) sin lanzar', () => {
    const c = compileFilter({ mode: 'and', conds: [prop('gt', 'n', 'abc')] })
    if (c.ok) expect(matchIds([E('a', { properties: { n: 5 } })], c.test)).toEqual([])
    else expect(c.error.code).toMatch(/number_invalid|date_invalid/)
  })

  it('F3a-05: > contra texto o NaN en la entidad no casa y no lanza', () => {
    const ents = [E('a', { properties: { n: 'hola' } }), E('b', { properties: { n: NaN } }), E('c', { properties: { n: null } }), E('d', { properties: { n: Infinity } })]
    expect(() => one(prop('gt', 'n', '0'), ents)).not.toThrow()
    const r = one(prop('gt', 'n', '0'), ents)
    expect(r).not.toContain('a')
    expect(r).not.toContain('b')
    expect(r).not.toContain('c')
  })

  it('F3a-05: between con fechas válidas es inclusivo en los extremos', () => {
    const ents = [E('a', { properties: { d: '2026-01-01' } }), E('b', { properties: { d: '2026-06-15' } }), E('c', { properties: { d: '2026-12-31' } }), E('d', { properties: { d: '2027-01-01' } })]
    expect(one(prop('between', 'd', '2026-01-01', '2026-12-31'), ents)).toEqual(['a', 'b', 'c'])
  })

  it('F3a-05: between con límites invertidos: o error explicado o rango normalizado, nunca vacío silencioso por bug', () => {
    const ents = [E('b', { properties: { d: '2026-06-15' } })]
    const c = compileFilter({ mode: 'and', conds: [prop('between', 'd', '2026-12-31', '2026-01-01')] })
    if (c.ok) expect(matchIds(ents, c.test)).toEqual(['b'])
    else expect(c.error.index).toBe(0)
  })

  it('F3a-05: fechas imposibles (2026-02-30, mes 13) se rechazan con date_invalid', () => {
    for (const d of ['2026-02-30', '2026-13-01', '2026-00-10', 'ayer', '']) {
      const c = compileFilter({ mode: 'and', conds: [prop('between', 'd', d, '2026-12-31')] })
      expect(c.ok, d).toBe(false)
      if (!c.ok) expect(c.error.code).toBe('date_invalid')
    }
  })

  it('F3a-05: between con límite 2 ausente no lanza', () => {
    expect(() => compileFilter({ mode: 'and', conds: [prop('between', 'd', '2026-01-01')] })).not.toThrow()
  })

  it('F3a-05: 29 de febrero solo existe en año bisiesto', () => {
    expect(compileFilter({ mode: 'and', conds: [prop('between', 'd', '2024-02-29', '2024-03-01')] }).ok).toBe(true)
    expect(compileFilter({ mode: 'and', conds: [prop('between', 'd', '2026-02-29', '2026-03-01')] }).ok).toBe(false)
  })

  it('F3a-05: valores de propiedad con fechas basura no casan y no lanzan', () => {
    const ents = [E('a', { properties: { d: 'no es fecha' } }), E('b', { properties: { d: 12345 } }), E('c', { properties: { d: {} } })]
    expect(() => one(prop('between', 'd', '2026-01-01', '2026-12-31'), ents)).not.toThrow()
    expect(one(prop('between', 'd', '2026-01-01', '2026-12-31'), [ents[0]!])).toEqual([])
  })
})

describe('F3a-05 filtros: tipo, bookmark, peso, transform, procedencia', () => {
  it('F3a-05: tipo con lista vacía no casa nada (o todo) sin lanzar', () => {
    expect(() => one({ kind: 'type', types: [] }, [E('a')])).not.toThrow()
  })

  it('F3a-05: bookmark con null selecciona las entidades sin marcador', () => {
    const ents = [E('a', { bookmark: 'red' }), E('b'), E('c', { bookmark: 'blue' })]
    expect(one({ kind: 'bookmark', colors: [null] }, ents)).toEqual(['b'])
    expect(one({ kind: 'bookmark', colors: ['red', null] }, ents)).toEqual(['a', 'b'])
    expect(one({ kind: 'bookmark', colors: ['green'] }, ents)).toEqual([])
    expect(one({ kind: 'bookmark', colors: ['__proto__'] }, ents)).toEqual([])
  })

  it('F3a-05: peso con min y max es inclusivo; sin límites no excluye; invertido no rompe', () => {
    const ents = [0, 1, 2, 3, 4, 5].map((w) => E(`w${w}`, { weight: w }))
    expect(one({ kind: 'weight', min: 2, max: 4 }, ents)).toEqual(['w2', 'w3', 'w4'])
    expect(one({ kind: 'weight', min: 4 }, ents)).toEqual(['w4', 'w5'])
    expect(one({ kind: 'weight', max: 1 }, ents)).toEqual(['w0', 'w1'])
    expect(one({ kind: 'weight' }, ents)).toHaveLength(6)
    expect(() => one({ kind: 'weight', min: 5, max: 1 }, ents)).not.toThrow()
  })

  it('F3a-05: peso con NaN o Infinity no lanza', () => {
    const ents = [E('a', { weight: NaN }), E('b', { weight: Infinity }), E('c', { weight: -Infinity })]
    expect(() => one({ kind: 'weight', min: 0 }, ents)).not.toThrow()
    expect(one({ kind: 'weight', min: 0 }, ents)).not.toContain('a')
    expect(() => compileFilter({ mode: 'and', conds: [{ kind: 'weight', min: NaN }] })).not.toThrow()
  })

  it('F3a-05: transform de origen con provenance null, basura o vacía no lanza', () => {
    const bad: unknown[] = [undefined, [], [null], [undefined], [1, 'x', true], [{}], [{ transform_id: 5 }], [[]], 'str' as unknown as unknown[], null as unknown as unknown[]]
    const ents = bad.map((p, i) => E(`e${i}`, { provenance: p as unknown[] }))
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'transform', ids: ['core.dns.a'] }] })
    expect(c.ok).toBe(true)
    if (c.ok) {
      expect(() => matchIds(ents, c.test)).not.toThrow()
      expect(matchIds(ents, c.test)).toEqual([])
    }
  })

  it('F3a-05: fecha de procedencia con provenance basura no lanza ni casa', () => {
    const ents = [E('a'), E('b', { provenance: [null] }), E('c', { provenance: [{ at: 'basura' }] }), E('d', { provenance: [{}] })]
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'provDate', from: '2026-01-01', to: '2026-12-31' }] })
    expect(c.ok).toBe(true)
    if (c.ok) {
      expect(() => matchIds(ents, c.test)).not.toThrow()
      expect(matchIds(ents, c.test)).toEqual([])
    }
  })

  it('F3a-05: provDate con fecha imposible da date_invalid', () => {
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'provDate', from: '2026-02-30' }] })
    expect(c).toEqual({ ok: false, error: { index: 0, code: 'date_invalid' } })
  })
})

describe('F3a-05 filtros: combinación Y/O', () => {
  const ents = [E('a', { weight: 1, bookmark: 'red' }), E('b', { weight: 5, bookmark: 'red' }), E('c', { weight: 5 })]
  const c1: Cond = { kind: 'bookmark', colors: ['red'] }
  const c2: Cond = { kind: 'weight', min: 5 }

  it('F3a-05: AND intersecta y OR une', () => {
    expect(run({ mode: 'and', conds: [c1, c2] }, ents)).toEqual(['b'])
    expect(run({ mode: 'or', conds: [c1, c2] }, ents)).toEqual(['a', 'b', 'c'])
  })

  it('F3a-05: lista de condiciones vacía no lanza (AND: todo, OR: nada o todo, pero coherente)', () => {
    const a = compileFilter({ mode: 'and', conds: [] })
    const o = compileFilter({ mode: 'or', conds: [] })
    expect(a.ok && o.ok).toBe(true)
    if (a.ok) expect(matchIds(ents, a.test)).toHaveLength(3)
    if (o.ok) expect([0, 3]).toContain(matchIds(ents, o.test).length)
  })

  it('F3a-05: modo desconocido no lanza', () => {
    expect(() => compileFilter({ mode: 'xor' as 'and', conds: [c1] })).not.toThrow()
  })

  it('F3a-05: kind desconocido no lanza al compilar ni al evaluar', () => {
    expect(() => {
      const c = compileFilter({ mode: 'and', conds: [{ kind: 'nada' } as unknown as Cond] })
      if (c.ok) c.test(ents[0]!)
    }).not.toThrow()
  })

  it('F3a-05: el error apunta a la condición culpable entre varias', () => {
    const c = compileFilter({ mode: 'or', conds: [c1, c2, prop('regex', 'value', '['), prop('regex', 'value', '(')] })
    expect(c).toEqual({ ok: false, error: { index: 2, code: 'regex_invalid' } })
  })

  it('F3a-05: matchIds con 100.000 entidades es rápido y devuelve ids únicos', () => {
    const big = Array.from({ length: 100_000 }, (_, i) => E(`e${i}`, { weight: i % 10 }))
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'weight', min: 9 }] })
    if (!c.ok) throw new Error('x')
    const t = performance.now()
    const r = matchIds(big, c.test)
    expect(performance.now() - t).toBeLessThan(2000)
    expect(r).toHaveLength(10_000)
    expect(new Set(r).size).toBe(r.length)
  })
})

describe('F3a-06 búsqueda en el grafo', () => {
  const ents = [
    E('a', { value: 'Café Central' }),
    E('b', { value: 'otro', properties: { ciudad: 'CAFÉ de Madrid' } }),
    E('c', { value: 'nada' }),
    E('d', { value: 'cafe', properties: { n: 42, nested: { deep: 'café' } } }),
  ]

  it('F3a-06: consulta vacía o solo espacios no devuelve todo el grafo', () => {
    for (const q of ['', ' ', '   ', '\t\n']) expect(searchGraph(ents, q), JSON.stringify(q)).toEqual([])
  })

  it('F3a-06: sin mayúsculas ni acentos, en valor y en propiedades', () => {
    for (const q of ['cafe', 'CAFÉ', 'Cafe', 'cAfÉ']) {
      const r = searchGraph(ents, q)
      expect(new Set(r), q).toEqual(new Set(['a', 'b', 'd']))
    }
  })

  it('F3a-06: las coincidencias en el valor van antes que las de propiedades', () => {
    const r = searchGraph(ents, 'cafe')
    expect(r.indexOf('b')).toBeGreaterThan(r.indexOf('a'))
    expect(r.indexOf('b')).toBeGreaterThan(r.indexOf('d'))
  })

  it('F3a-06: sin resultados devuelve lista vacía; sin entidades también', () => {
    expect(searchGraph(ents, 'zzzz')).toEqual([])
    expect(searchGraph([], 'x')).toEqual([])
  })

  it('F3a-06: sin repeticiones aunque casen valor y varias propiedades', () => {
    const r = searchGraph([E('a', { value: 'foo', properties: { x: 'foo', y: 'foo' } })], 'foo')
    expect(r).toEqual(['a'])
  })

  it('F3a-06: la consulta se toma literal, no como regex', () => {
    const e = [E('a', { value: 'a.b' }), E('b', { value: 'axb' }), E('c', { value: '(' })]
    expect(searchGraph(e, 'a.b')).toEqual(['a'])
    expect(() => searchGraph(e, '(')).not.toThrow()
    expect(searchGraph(e, '(')).toEqual(['c'])
    expect(() => searchGraph(e, '[a-')).not.toThrow()
    expect(() => searchGraph(e, '\\')).not.toThrow()
  })

  it('F3a-06: propiedades con null, undefined, objetos o referencias circulares no lanzan', () => {
    const circ: Record<string, unknown> = {}
    circ.self = circ
    const e = [E('a', { properties: { x: null, y: undefined, z: circ, w: [1, [2]] } })]
    expect(() => searchGraph(e, 'x')).not.toThrow()
  })

  it('F3a-06: consulta de 100.000 caracteres no cuelga', () => {
    const t = performance.now()
    expect(searchGraph(ents, 'a'.repeat(100_000))).toEqual([])
    expect(performance.now() - t).toBeLessThan(1000)
  })

  it('F3a-06: números en propiedades se pueden buscar', () => {
    expect(searchGraph(ents, '42')).toContain('d')
  })

  it('F3a-06: letras compuestas y combinantes sueltas casan igual (NFD vs NFC)', () => {
    const nfd = 'café'
    expect(searchGraph([E('a', { value: 'Café' })], nfd)).toEqual(['a'])
    expect(searchGraph([E('a', { value: nfd })], 'café')).toEqual(['a'])
  })

  it('F3a-06: norm quita acentos, pasa a minúsculas y es idempotente', () => {
    expect(norm('ÁÉÍÓÚ ñ Ü')).toBe('aeiou n u')
    expect(norm(norm('Café'))).toBe(norm('Café'))
    expect(norm('')).toBe('')
  })
})
