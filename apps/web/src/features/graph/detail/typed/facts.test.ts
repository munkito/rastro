import { describe, expect, it } from 'vitest'
import { GraphModel } from '../../sync/model'
import type { Entity, Link } from '../../sync/types'
import { evaluate, type EntityFact } from './facts'

const ent = (id: string, type_id: string, value: string, properties: Record<string, unknown> = {}): Entity =>
  ({ id, type_id, value, properties, display_overrides: {}, weight: 0, bookmark: null, note: '', overlays: [], pinned: false, x: 0, y: 0 }) as unknown as Entity
const link = (id: string, s: string, t: string, label = ''): Link =>
  ({ id, source_id: s, target_id: t, label, properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 }) as unknown as Link

function model(entities: Entity[], links: Link[]) {
  const m = new GraphModel()
  m.load(entities, links)
  return m
}
const fact = (f: Partial<EntityFact>): EntityFact =>
  ({ package: 'core', id: 'x', label: 'X', label_en: 'X', format: 'text', from: [], ...f }) as EntityFact

describe('evaluate (F6c-01)', () => {
  const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: '', vt_registrar: 'Reg SA', expires_at: '2027-01-02T00:00:00Z' })
  const ns1 = ent('n1', 'rastro.NSRecord', 'a.ns.net')
  const ns2 = ent('n2', 'rastro.NSRecord', 'b.ns.net')
  const spf = ent('t1', 'rastro.Phrase', 'v=spf1 include:x -all')
  const other = ent('t2', 'rastro.Phrase', 'google-site-verification=1')
  const sub1 = ent('s1', 'rastro.DNSName', 'a.ex.com', { first_seen: '2020-05-01', last_seen: '2023-01-01' })
  const sub2 = ent('s2', 'rastro.DNSName', 'b.ex.com', { first_seen: '2019-02-01', last_seen: '2024-03-01' })
  const m = model([d, ns1, ns2, spf, other, sub1, sub2], [
    link('l1', 'd', 'n1', 'NS'), link('l2', 'n2', 'd', 'NS'), link('l3', 'd', 't1', 'TXT'), link('l4', 'd', 't2', 'TXT'),
    link('l5', 'd', 's1', 'certificado'), link('l6', 'd', 's2', 'certificado'),
  ])

  it('property: la primera con valor, saltando vacías', () => {
    expect(evaluate(fact({ property: ['registrar', 'vt_registrar'] }), d, m)).toEqual({ kind: 'value', value: 'Reg SA' })
  })
  it('property ausente → sin datos', () => {
    expect(evaluate(fact({ property: ['registered_at'] }), d, m)).toEqual({ kind: 'empty' })
  })
  it('neighbors count, en los dos sentidos del enlace', () => {
    expect(evaluate(fact({ neighbors: { types: ['rastro.NSRecord'], show: 'count' } }), d, m)).toEqual({ kind: 'value', value: 2 })
  })
  it('neighbors list respeta max y ordena por valor', () => {
    const r = evaluate(fact({ neighbors: { types: ['rastro.NSRecord'], show: 'list', max: 1 } }), d, m)
    expect(r).toEqual({ kind: 'list', items: [{ id: 'n1', value: 'a.ns.net' }], more: 1 })
  })
  it('exists con label y match', () => {
    const f = fact({ format: 'bool', neighbors: { types: ['rastro.Phrase'], labels: ['TXT'], match: '^v=spf1', show: 'exists' } })
    expect(evaluate(f, d, m)).toEqual({ kind: 'value', value: true })
    const dm = fact({ format: 'bool', neighbors: { types: ['rastro.Phrase'], labels: ['TXT _dmarc'], match: '^v=DMARC1', show: 'exists' } })
    expect(evaluate(dm, d, m)).toEqual({ kind: 'empty' })
    const dk = fact({ format: 'bool', neighbors: { types: ['rastro.Phrase'], labels: ['TXT'], match: '^v=DKIM1', show: 'exists' } })
    expect(evaluate(dk, d, m)).toEqual({ kind: 'value', value: false })
  })
  it('min_max sobre una propiedad de las vecinas', () => {
    const f = fact({ format: 'date', neighbors: { types: ['rastro.DNSName'], labels: ['certificado'], show: 'min_max', property: 'first_seen' } })
    expect(evaluate(f, d, m)).toEqual({ kind: 'range', min: '2019-02-01', max: '2020-05-01' })
    const g = fact({ format: 'date', neighbors: { types: ['rastro.DNSName'], show: 'min_max', property: 'first_seen', property_max: 'last_seen' } })
    expect(evaluate(g, d, m)).toEqual({ kind: 'range', min: '2019-02-01', max: '2024-03-01' })
  })
  it('una expresión mala no rompe el panel', () => {
    expect(evaluate(fact({ neighbors: { types: ['rastro.Phrase'], match: '(', show: 'exists' } }), d, m)).toEqual({ kind: 'empty' })
  })
  it('match solo mira los primeros 512 caracteres', () => {
    const long = ent('t3', 'rastro.Phrase', 'x'.repeat(600) + 'v=spf1')
    const mm = model([d, long], [link('l', 'd', 't3', 'TXT')])
    expect(evaluate(fact({ neighbors: { types: ['rastro.Phrase'], match: 'v=spf1', show: 'exists' } }), d, mm)).toEqual({ kind: 'value', value: false })
  })
  it('enlaces a entidades que aún no están se ignoran', () => {
    const mm = model([d], [link('l', 'd', 'nope', 'NS')])
    expect(evaluate(fact({ neighbors: { types: ['rastro.NSRecord'], show: 'count' } }), d, mm)).toEqual({ kind: 'empty' })
  })
  it('5.000 vecinas: lista recortada y el resto contado', () => {
    const many = Array.from({ length: 5000 }, (_, i) => ent('p' + i, 'rastro.Port', String(i)))
    const mm = model([d, ...many], many.map((p, i) => link('k' + i, 'd', p.id, 'abierto')))
    const r = evaluate(fact({ neighbors: { types: ['rastro.Port'], show: 'list', max: 20 } }), d, mm)
    expect(r).toMatchObject({ kind: 'list', more: 4980 })
  })
  it('un subtipo cuenta como su tipo (Company es una Organization)', () => {
    const c = ent('c', 'rastro.Company', 'ACME SA')
    const mm = model([d, c], [link('l', 'd', 'c', 'registrador')])
    const types = { 'rastro.Company': { ancestors: ['rastro.Organization'] } }
    expect(evaluate(fact({ neighbors: { types: ['rastro.Organization'], show: 'count' } }), d, mm, types)).toEqual({ kind: 'value', value: 1 })
  })
})
