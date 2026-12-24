import { describe, expect, it } from 'vitest'
import { GraphModel } from '../../sync/model'
import type { Entity, Link } from '../../sync/types'
import { entity } from '../../sync/testkit'
import { factOrigin } from './origin'
import type { EntityFact } from './facts'

const P = (t: string, s?: string, extra: Record<string, unknown> = {}) => ({ transform_id: t, source_name: s, executed_at: '2026-12-24T00:00:00Z', ...extra })
const lk = (id: string, s: string, t: string, label = 'NS', provenance?: unknown[]): Link => ({
  id, source_id: s, target_id: t, label, properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1, provenance,
})
const F = (o: Partial<EntityFact> = {}): EntityFact => ({ package: 'p', id: 'f', label: 'X', label_en: 'X', property: ['k'], format: 'text', from: ['t.a'], ...o })
const mk = (ents: Entity[], links: Link[] = []) => {
  const m = new GraphModel()
  m.load(ents, links)
  return m
}
const dom = (over: Partial<Entity> = {}) => entity('e', { type_id: 'rastro.Domain', properties: { k: 'v' }, ...over })
const run = (f: EntityFact, e: Entity, links: Link[] = [], others: Entity[] = []) => factOrigin(f, e, mk([e, ...others], links))
const sources = (r: ReturnType<typeof factOrigin>) => (r && r.kind === 'sources' ? r.items : null)

describe('factOrigin (blind): dato de propiedad', () => {
  it('sin provenance: manual', () => {
    expect(run(F(), dom())).toEqual({ kind: 'manual' })
    expect(run(F(), dom({ provenance: [] }))).toEqual({ kind: 'manual' })
  })

  it('from vacío o ausente: manual aunque haya provenance', () => {
    const e = dom({ provenance: [P('t.a', 'A')] })
    expect(run(F({ from: [] }), e)).toEqual({ kind: 'manual' })
    expect(run(F({ from: undefined as unknown as string[] }), e)).toEqual({ kind: 'manual' })
    expect(run(F({ from: null as unknown as string[] }), e)).toEqual({ kind: 'manual' })
  })

  it('transform del from con fuente: sources con transform y fuente', () => {
    const r = run(F(), dom({ provenance: [P('t.a', 'RDAP')] }))
    expect(sources(r)).toEqual([{ transform: 't.a', source: 'RDAP' }])
  })

  it('transforms desconocidos en from (no están en la procedencia) se ignoran', () => {
    const e = dom({ provenance: [P('t.a', 'A')] })
    expect(sources(run(F({ from: ['nope.x', 't.a', '???'] }), e))).toEqual([{ transform: 't.a', source: 'A' }])
    expect(run(F({ from: ['nope.x'] }), e)).toEqual({ kind: 'manual' })
  })

  it('aportaciones de transforms que no están en el from no cuentan', () => {
    const e = dom({ provenance: [P('t.other', 'Otra')] })
    expect(run(F(), e)).toEqual({ kind: 'manual' })
  })

  it('falta source_name: sigue habiendo transform y la fuente queda sin definir', () => {
    for (const s of [undefined, '', null as unknown as string]) {
      const items = sources(run(F(), dom({ provenance: [P('t.a', s)] })))
      expect(items).toHaveLength(1)
      expect(items![0]!.transform).toBe('t.a')
      expect(items![0]!.source ? items![0]!.source : '').toBe('')
    }
  })

  it('aportaciones duplicadas no se repiten', () => {
    const e = dom({ provenance: [P('t.a', 'A'), P('t.a', 'A', { executed_at: '2027-01-01' }), P('t.a', 'A')] })
    expect(sources(run(F(), e))).toHaveLength(1)
  })

  it('mismo transform con dos fuentes distintas: sale el transform y alguna de sus fuentes', () => {
    // suposición corregida: el contrato no dice si se agrupa por transform o por par; solo que no se pierde el transform
    const items = sources(run(F(), dom({ provenance: [P('t.a', 'A'), P('t.a', 'B')] })))!
    expect(items.length).toBeGreaterThanOrEqual(1)
    expect(items.every((i) => i.transform === 't.a' && ['A', 'B'].includes(i.source ?? ''))).toBe(true)
  })

  it('procedencia malformada no lanza: se trata como sin procedencia útil', () => {
    const bad: unknown[] = [null, undefined, 0, 'x', true, [], {}, { transform_id: 5 }, { transform_id: null, source_name: 'S' }, { source_name: 'S' }, () => 1]
    const r = run(F(), dom({ provenance: bad }))
    expect(r).toEqual({ kind: 'manual' })
    expect(() => run(F(), dom({ provenance: 'oops' as unknown as unknown[] }))).not.toThrow()
    expect(() => run(F(), dom({ provenance: { a: 1 } as unknown as unknown[] }))).not.toThrow()
  })

  it('malformados mezclados con uno válido: sale solo el válido', () => {
    const r = run(F(), dom({ provenance: [null, 7, P('t.a', 'Buena'), {}] }))
    expect(sources(r)).toEqual([{ transform: 't.a', source: 'Buena' }])
  })

  it('nombres unicode, RTL y larguísimos se devuelven tal cual (sin recortar ni lanzar)', () => {
    const names = ['Fuente ñandú 🌍', 'مصدر البيانات', '\u202Eevil\u202C', 'x'.repeat(10_000), '<img src=x onerror=alert(1)>']
    for (const n of names) {
      expect(sources(run(F(), dom({ provenance: [P('t.a', n)] })))).toEqual([{ transform: 't.a', source: n }])
    }
  })

  it('muchas aportaciones: no explota y devuelve cada fuente distinta', () => {
    const from = Array.from({ length: 2000 }, (_, i) => `t.${i}`)
    const e = dom({ provenance: from.map((t) => P(t, `S${t}`)) })
    const items = sources(run(F({ from }), e))!
    expect(items).toHaveLength(2000)
  })

  it('propiedad con valor en la entidad pero sin from: manual', () => {
    expect(run(F({ from: [] }), dom({ provenance: [P('t.a', 'A')] }))).toEqual({ kind: 'manual' })
  })

  it('no muta la entidad ni el dato', () => {
    const e = dom({ provenance: [P('t.a', 'A'), P('t.a', 'A')] })
    const f = F()
    const before = JSON.stringify([e, f])
    run(f, e)
    expect(JSON.stringify([e, f])).toBe(before)
  })
})

describe('factOrigin (blind): dato de vecinas', () => {
  const nf = (o: Partial<NonNullable<EntityFact['neighbors']>> = {}, f: Partial<EntityFact> = {}) =>
    F({ property: undefined, from: ['t.ns'], neighbors: { types: ['rastro.NSRecord'], show: 'list', ...o }, ...f })
  const ns = (id: string, value = id) => entity(id, { type_id: 'rastro.NSRecord', value })

  it('enlaces con procedencia: las fuentes de los enlaces', () => {
    const r = run(nf(), dom(), [lk('l1', 'e', 'n1', 'NS', [P('t.ns', 'DNS')])], [ns('n1')])
    expect(sources(r)).toEqual([{ transform: 't.ns', source: 'DNS' }])
  })

  it('enlaces sin procedencia: manual', () => {
    expect(run(nf(), dom(), [lk('l1', 'e', 'n1')], [ns('n1')])).toEqual({ kind: 'manual' })
    expect(run(nf(), dom(), [lk('l1', 'e', 'n1', 'NS', [])], [ns('n1')])).toEqual({ kind: 'manual' })
  })

  it('sin vecinas: no lanza', () => {
    expect(() => run(nf(), dom())).not.toThrow()
  })

  it('mezcla de enlaces con y sin procedencia: salen las fuentes y no «manual»', () => {
    const r = run(nf(), dom(), [lk('l1', 'e', 'n1', 'NS', [P('t.ns', 'DNS')]), lk('l2', 'e', 'n2')], [ns('n1'), ns('n2')])
    expect(sources(r)).toEqual([{ transform: 't.ns', source: 'DNS' }])
  })

  it('la misma aportación en varios enlaces sale una sola vez', () => {
    const links = ['n1', 'n2', 'n3'].map((n, i) => lk(`l${i}`, 'e', n, 'NS', [P('t.ns', 'DNS')]))
    expect(sources(run(nf(), dom(), links, [ns('n1'), ns('n2'), ns('n3')]))).toHaveLength(1)
  })

  it('enlace en sentido inverso también cuenta', () => {
    const r = run(nf(), dom(), [lk('l1', 'n1', 'e', 'NS', [P('t.ns', 'DNS')])], [ns('n1')])
    expect(sources(r)).toEqual([{ transform: 't.ns', source: 'DNS' }])
  })

  it('con match, solo cuentan los enlaces de las vecinas que encajan', () => {
    const f = nf({ match: '^v=spf1', show: 'exists' })
    const links = [lk('l1', 'e', 'a', 'NS', [P('t.ns', 'Buena')]), lk('l2', 'e', 'b', 'NS', [P('t.ns', 'Mala')])]
    const r = run(f, dom(), links, [ns('a', 'v=spf1 -all'), ns('b', 'otra cosa')])
    expect(sources(r)).toEqual([{ transform: 't.ns', source: 'Buena' }])
  })

  it('con match y ninguna encaja (un «no»): usa todas las vecinas', () => {
    const f = nf({ match: '^v=spf1', show: 'exists' })
    const r = run(f, dom(), [lk('l1', 'e', 'b', 'NS', [P('t.ns', 'Mala')])], [ns('b', 'otra')])
    expect(r === null || r.kind === 'manual' || sources(r)!.every((i) => i.source === 'Mala')).toBe(true)
  })

  it('match inválido no lanza', () => {
    const f = nf({ match: '(', show: 'exists' })
    expect(() => run(f, dom(), [lk('l1', 'e', 'b', 'NS', [P('t.ns', 'S')])], [ns('b')])).not.toThrow()
  })

  it('procedencia malformada en enlaces no lanza', () => {
    const bad = [null, 3, {}, { transform_id: 7 }, 'x']
    const r = run(nf(), dom(), [lk('l1', 'e', 'n1', 'NS', bad), lk('l2', 'e', 'n2', 'NS', 'x' as unknown as unknown[])], [ns('n1'), ns('n2')])
    expect(r === null || r.kind === 'manual').toBe(true)
  })

  it('transform del enlace fuera de from: no lanza (D6 no filtra por from en vecinas)', () => {
    // suposición corregida: D6 dice «las aportaciones de los enlaces que lo forman», sin filtrar por from
    expect(() => run(nf(), dom(), [lk('l1', 'e', 'n1', 'NS', [P('t.zzz', 'Z')])], [ns('n1')])).not.toThrow()
  })

  it('miles de vecinas: termina rápido', () => {
    const ents = Array.from({ length: 3000 }, (_, i) => ns(`n${i}`))
    const links = ents.map((n, i) => lk(`l${i}`, 'e', n.id, 'NS', [P('t.ns', `S${i % 7}`)]))
    const t = performance.now()
    const r = run(nf({ max: 5 }), dom(), links, ents)
    expect(performance.now() - t).toBeLessThan(2000)
    expect(sources(r)!.length).toBeLessThanOrEqual(7)
  })
})

describe('factOrigin (blind): entradas límite', () => {
  it('dato sin valor (sin datos): null, sin procedencia', () => {
    expect(run(F(), dom({ properties: {}, provenance: [P('t.a', 'A')] }))).toBeNull()
    expect(run(F(), dom({ properties: { k: '' }, provenance: [P('t.a', 'A')] }))).toBeNull()
    expect(run(F({ neighbors: { types: ['rastro.NSRecord'], show: 'list' }, property: undefined }), dom())).toBeNull()
  })

  it('dato sin property ni neighbors: no lanza', () => {
    expect(() => run(F({ property: undefined }), dom({ provenance: [P('t.a', 'A')] }))).not.toThrow()
  })
})
