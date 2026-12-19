import { describe, expect, it } from 'vitest'
import { compileFilter, MAX_REGEX, matchIds, norm, searchGraph, type Filter, type FilterEntity } from './filter'

const E = (id: string, over: Partial<FilterEntity> = {}): FilterEntity => ({
  id,
  type_id: 'rastro.Domain',
  value: id,
  properties: {},
  bookmark: null,
  weight: 0,
  provenance: [],
  ...over,
})
const ents = [
  E('example.com', { properties: { registrar: 'Gandi', port: 443 }, weight: 50, bookmark: 'red' }),
  E('ejemplo.es', { properties: { registrar: 'Dinahosting', created: '2020-05-01' }, weight: 10 }),
  E('1.2.3.4', { type_id: 'rastro.IPv4Address', properties: { port: '8080' }, provenance: [{ transform_id: 'core.dns.domain_to_ipv4', executed_at: '2026-12-10T10:00:00Z' }] }),
  E('Café.org', { properties: { note: 'Señal' } }),
]
const run = (f: Filter) => {
  const c = compileFilter(f)
  if (!c.ok) throw new Error(c.error.code)
  return matchIds(ents, c.test)
}

describe('filtros (F3a-05)', () => {
  it('sin condiciones casa con todo', () => {
    expect(run({ mode: 'and', conds: [] })).toHaveLength(4)
  })
  it('por tipo', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'type', types: ['rastro.IPv4Address'] }] })).toEqual(['1.2.3.4'])
  })
  it('= y ≠ sin mayúsculas ni acentos; la que no tiene la propiedad es distinta', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'registrar', op: 'eq', value: 'GANDI' }] })).toEqual(['example.com'])
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'registrar', op: 'ne', value: 'gandi' }] })).toEqual(['ejemplo.es', '1.2.3.4', 'Café.org'])
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'note', op: 'eq', value: 'senal' }] })).toEqual(['Café.org'])
  })
  it('«value» es el valor de la entidad; contiene', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'contains', value: 'cafe' }] })).toEqual(['Café.org'])
  })
  it('> y < solo comparan números; un texto no casa', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'port', op: 'gt', value: '1000' }] })).toEqual(['1.2.3.4'])
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'registrar', op: 'gt', value: '1' }] })).toEqual([])
    expect(compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'port', op: 'lt', value: 'abc' }] })).toMatchObject({ ok: false, error: { index: 0, code: 'number_invalid' } })
  })
  it('entre fechas, ambos días incluidos; fecha mal escrita se explica', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'created', op: 'between', value: '2020-01-01', value2: '2020-05-01' }] })).toEqual(['ejemplo.es'])
    expect(compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'created', op: 'between', value: '2020-13-45', value2: '' }] })).toMatchObject({ ok: false, error: { code: 'date_invalid' } })
  })
  it('regex: sin mayúsculas; inválida o demasiado larga se explica y no se aplica', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: '^EJ.*\\.es$' }] })).toEqual(['ejemplo.es'])
    expect(compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: '(' }] })).toMatchObject({ ok: false, error: { code: 'regex_invalid' } })
    expect(compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: 'a'.repeat(MAX_REGEX + 1) }] })).toMatchObject({ ok: false, error: { code: 'regex_long' } })
  })
  it('regex sobre un valor enorme solo mira los primeros 2048 caracteres', () => {
    const big = [E('x', { value: 'a'.repeat(3000) + 'FIN' })]
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: 'FIN' }] })
    expect(c.ok && matchIds(big, c.test)).toEqual([])
  })
  it('bookmark (null = sin bookmark) y rango de peso', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'bookmark', colors: ['red'] }] })).toEqual(['example.com'])
    expect(run({ mode: 'and', conds: [{ kind: 'bookmark', colors: [null] }] })).toHaveLength(3)
    expect(run({ mode: 'and', conds: [{ kind: 'weight', min: 10, max: 49 }] })).toEqual(['ejemplo.es'])
  })
  it('transform de origen y fecha de procedencia', () => {
    expect(run({ mode: 'and', conds: [{ kind: 'transform', ids: ['core.dns.domain_to_ipv4'] }] })).toEqual(['1.2.3.4'])
    expect(run({ mode: 'and', conds: [{ kind: 'provDate', from: '2026-12-10', to: '2026-12-10' }] })).toEqual(['1.2.3.4'])
    expect(run({ mode: 'and', conds: [{ kind: 'provDate', from: '2026-12-11' }] })).toEqual([])
  })
  it('Y y O', () => {
    const a = { kind: 'type' as const, types: ['rastro.Domain'] }
    const b = { kind: 'weight' as const, min: 20 }
    expect(run({ mode: 'and', conds: [a, b] })).toEqual(['example.com'])
    expect(run({ mode: 'or', conds: [{ kind: 'type', types: ['rastro.IPv4Address'] }, b] })).toEqual(['example.com', '1.2.3.4'])
  })
  it('propiedades raras (objetos, null, listas) no rompen nada', () => {
    const odd = [E('o', { properties: { x: { a: 1 }, y: null, z: [1, 2] } })]
    for (const op of ['eq', 'ne', 'contains', 'gt'] as const) {
      const c = compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'x', op, value: '1' }] })
      expect(c.ok && (() => matchIds(odd, c.test))).not.toThrow()
    }
    const z = compileFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'z', op: 'contains', value: '2' }] })
    expect(z.ok && matchIds(odd, z.test)).toEqual(['o'])
  })
})

describe('búsqueda en el grafo (F3a-06)', () => {
  it('sin mayúsculas ni acentos, en valor y propiedades', () => {
    expect(searchGraph(ents, 'CAFE')).toEqual(['Café.org'])
    expect(searchGraph(ents, 'dinahost')).toEqual(['ejemplo.es'])
    expect(searchGraph(ents, 'señal')).toEqual(['Café.org'])
  })
  it('las coincidencias en el valor van primero', () => {
    const xs = [E('a', { properties: { k: 'zeta' } }), E('zeta.com')]
    expect(searchGraph(xs, 'zeta')).toEqual(['zeta.com', 'a'])
  })
  it('vacía o solo espacios no busca', () => {
    expect(searchGraph(ents, '   ')).toEqual([])
  })
  it('norm quita acentos y mayúsculas', () => {
    expect(norm('ÁÉÍÓÚÑ')).toBe('aeioun')
  })
  it('un peso que no es un número se explica', () => {
    expect(compileFilter({ mode: 'and', conds: [{ kind: 'weight', min: NaN }] })).toEqual({ ok: false, error: { index: 0, code: 'number_invalid' } })
  })
  it('fechas de procedencia al revés se entienden como el mismo intervalo', () => {
    const c = compileFilter({ mode: 'and', conds: [{ kind: 'provDate', from: '2026-12-31', to: '2026-01-01' }] })
    expect(c.ok && c.test({ id: 'a', type_id: 't', value: '', properties: {}, bookmark: null, weight: 0, provenance: [{ executed_at: '2026-06-01T10:00:00Z' }] })).toBe(true)
  })
})
