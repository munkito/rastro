import { describe, expect, it } from 'vitest'
import { GraphModel } from '../../sync/model'
import type { Entity, Link } from '../../sync/types'
import type { EntityFact } from './facts'
import { factOrigin } from './origin'

const prov = (transform_id: string, source_name?: string) => ({ transform_id, source_name, executed_at: '2026-12-24T00:00:00Z' })
const ent = (id: string, type_id: string, value: string, properties: Record<string, unknown> = {}, provenance: unknown[] = []): Entity =>
  ({ id, type_id, value, properties, provenance, display_overrides: {}, weight: 0, bookmark: null, note: '', overlays: [], pinned: false, x: 0, y: 0 }) as unknown as Entity
const link = (id: string, s: string, t: string, label = '', provenance: unknown[] = []): Link =>
  ({ id, source_id: s, target_id: t, label, provenance, properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 }) as unknown as Link
const fact = (f: Partial<EntityFact>): EntityFact =>
  ({ package: 'core', id: 'x', label: 'X', label_en: 'X', format: 'text', from: [], ...f }) as EntityFact
function model(entities: Entity[], links: Link[]) {
  const m = new GraphModel()
  m.load(entities, links)
  return m
}

describe('factOrigin (F8, procedencia de cada dato del panel)', () => {
  const rdap = prov('core.rdap.domain', 'RDAP (bootstrap de IANA)')
  const vt = prov('core.virustotal.domain', 'VirusTotal')
  const dns = prov('core.dns.domain_to_ns', 'DNS')

  it('propiedad traída por un transform del `from`: ese transform y su fuente', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: 'Reg SA' }, [rdap, prov('core.dns.domain_to_mx', 'DNS')])
    const f = fact({ property: ['registrar'], from: ['core.rdap.domain', 'core.virustotal.domain'] })
    expect(factOrigin(f, d, model([d], []))).toEqual({ kind: 'sources', items: [{ transform: 'core.rdap.domain', source: 'RDAP (bootstrap de IANA)' }] })
  })

  it('propiedad sin aportación de ningún transform del `from`: a mano o importada', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: 'Reg SA' }, [prov('core.dns.domain_to_mx', 'DNS')])
    expect(factOrigin(fact({ property: ['registrar'], from: ['core.rdap.domain'] }), d, model([d], []))).toEqual({ kind: 'manual' })
  })

  it('una entidad creada a mano, sin procedencia', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: 'Reg SA' })
    expect(factOrigin(fact({ property: ['registrar'], from: ['core.rdap.domain'] }), d, model([d], []))).toEqual({ kind: 'manual' })
  })

  it('dato sin valor: sin procedencia que mostrar', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', {}, [rdap])
    expect(factOrigin(fact({ property: ['registrar'], from: ['core.rdap.domain'] }), d, model([d], []))).toBeNull()
  })

  it('varias fuentes del `from`, sin repetir y en orden estable', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: 'Reg SA' }, [vt, rdap, rdap])
    const f = fact({ property: ['registrar'], from: ['core.rdap.domain', 'core.virustotal.domain'] })
    expect(factOrigin(f, d, model([d], []))).toEqual({
      kind: 'sources',
      items: [
        { transform: 'core.rdap.domain', source: 'RDAP (bootstrap de IANA)' },
        { transform: 'core.virustotal.domain', source: 'VirusTotal' },
      ],
    })
  })

  it('dato de vecinas: la procedencia de los enlaces que lo forman, de cualquier transform', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com')
    const n1 = ent('n1', 'rastro.NSRecord', 'a.ns.net')
    const n2 = ent('n2', 'rastro.NSRecord', 'b.ns.net')
    const f = fact({ neighbors: { types: ['rastro.NSRecord'], show: 'list', labels: ['NS'] }, from: ['core.dns.domain_to_ns'] })
    const m = model([d, n1, n2], [link('l1', 'd', 'n1', 'NS', [dns]), link('l2', 'd', 'n2', 'NS', [dns])])
    expect(factOrigin(f, d, m)).toEqual({ kind: 'sources', items: [{ transform: 'core.dns.domain_to_ns', source: 'DNS' }] })
  })

  it('dato de vecinas con enlaces dibujados a mano: a mano o importado', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com')
    const n1 = ent('n1', 'rastro.NSRecord', 'a.ns.net')
    const f = fact({ neighbors: { types: ['rastro.NSRecord'], show: 'count' }, from: ['core.dns.domain_to_ns'] })
    expect(factOrigin(f, d, model([d, n1], [link('l1', 'd', 'n1', 'NS')]))).toEqual({ kind: 'manual' })
  })

  it('con `match`, solo cuentan los enlaces de las vecinas que encajan', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com')
    const spf = ent('t1', 'rastro.Phrase', 'v=spf1 -all')
    const other = ent('t2', 'rastro.Phrase', 'otra')
    const f = fact({ neighbors: { types: ['rastro.Phrase'], show: 'exists', labels: ['TXT'], match: '^v=spf1' }, from: ['core.dns.domain_to_txt'] })
    const m = model([d, spf, other], [link('l1', 'd', 't1', 'TXT'), link('l2', 'd', 't2', 'TXT', [prov('core.dns.domain_to_txt', 'DNS')])])
    expect(factOrigin(f, d, m)).toEqual({ kind: 'manual' })
  })

  it('una procedencia malformada no rompe el panel', () => {
    const d = ent('d', 'rastro.Domain', 'ex.com', { registrar: 'x' }, [null, 7, 'x', { transform_id: 5 }, rdap])
    const r = factOrigin(fact({ property: ['registrar'], from: ['core.rdap.domain'] }), d, model([d], []))
    expect(r).toEqual({ kind: 'sources', items: [{ transform: 'core.rdap.domain', source: 'RDAP (bootstrap de IANA)' }] })
  })

  describe('valor escrito a mano tras el transform (F21)', () => {
    const f = fact({ property: ['registrar'], from: ['core.rdap.domain'] })
    const at = (updated_at?: string) => ({ ...ent('d', 'rastro.Domain', 'ex.com', { registrar: 'Yo' }, [prov('core.rdap.domain', 'RDAP')]), updated_at }) as Entity

    it('la entidad cambió mucho después de la última aportación: a mano, no del transform', () => {
      const d = at('2026-12-24T01:00:00Z')
      expect(factOrigin(f, d, model([d], []))).toEqual({ kind: 'manual' })
    })

    it('el cambio es el del propio transform (unos segundos): sigue atribuido', () => {
      const d = at('2026-12-24T00:00:03Z')
      expect(factOrigin(f, d, model([d], []))).toEqual({ kind: 'sources', items: [{ transform: 'core.rdap.domain', source: 'RDAP' }] })
    })

    it('sin `updated_at` o ilegible no se puede saber: se mantiene la atribución', () => {
      for (const u of [undefined, 'ayer']) {
        const d = at(u)
        expect(factOrigin(f, d, model([d], []))?.kind).toBe('sources')
      }
    })

    it('mide contra la aportación más reciente de cualquier transform', () => {
      const later = { transform_id: 'core.dns.domain_to_mx', source_name: 'DNS', executed_at: '2026-12-24T00:59:58Z' }
      const d = { ...ent('d', 'rastro.Domain', 'ex.com', { registrar: 'x' }, [prov('core.rdap.domain', 'RDAP'), later]), updated_at: '2026-12-24T01:00:00Z' } as Entity
      expect(factOrigin(f, d, model([d], []))?.kind).toBe('sources')
    })
  })
})
