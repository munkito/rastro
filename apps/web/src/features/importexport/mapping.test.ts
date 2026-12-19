import { describe, expect, it } from 'vitest'
import {
  buildMtgxMapping,
  buildTableMapping,
  draftFromMapping,
  emptyDraft,
  findTemplate,
  graphNameOf,
  initialTypeMap,
  validateDraft,
  type TableDraft,
} from './mapping'
import type { ImportTemplate } from './types'

const base = (): TableDraft => {
  const d = emptyDraft(4)
  d.columns[0] = { role: 'entity', typeId: 'rastro.Domain', of: null, name: '' }
  d.columns[1] = { role: 'entity', typeId: 'rastro.IPv4Address', of: null, name: '' }
  d.columns[2] = { role: 'property', typeId: '', of: 0, name: ' registrar ' }
  return d
}
const codes = (d: TableDraft) => validateDraft(d).map((i) => i.code)

describe('buildTableMapping', () => {
  it('construye el cuerpo de la API: entidades, propiedades, ignoradas y enlaces', () => {
    const d = base()
    d.links = [{ source: 0, target: 1, label: ' resuelve ' }]
    expect(buildTableMapping(d, 'Hoja1')).toEqual({
      header: true,
      sheet: 'Hoja1',
      columns: [
        { index: 0, role: 'entity', type_id: 'rastro.Domain' },
        { index: 1, role: 'entity', type_id: 'rastro.IPv4Address' },
        { index: 2, role: 'property', of: 0, name: 'registrar' },
        { index: 3, role: 'ignore' },
      ],
      links: [{ source: 0, target: 1, label: 'resuelve' }],
    })
  })

  it('sin hoja no manda `sheet` y respeta la cabecera', () => {
    const d = { ...base(), header: false }
    const m = buildTableMapping(d)
    expect(m.header).toBe(false)
    expect('sheet' in m).toBe(false)
  })
})

describe('validateDraft', () => {
  it('un borrador correcto no tiene problemas', () => {
    const d = base()
    d.links = [{ source: 0, target: 1, label: '' }]
    expect(validateDraft(d)).toEqual([])
  })

  it('exige al menos una entidad', () => {
    expect(codes(emptyDraft(3))).toEqual(['no_entity'])
  })

  it('una entidad sin tipo, una propiedad sin dueña, con dueña que no es entidad o sin nombre', () => {
    const d = base()
    d.columns[1] = { role: 'entity', typeId: '', of: null, name: '' }
    expect(codes(d)).toEqual(['type_missing'])
    d.columns[1]!.typeId = 'rastro.IPv4Address'
    d.columns[2] = { role: 'property', typeId: '', of: null, name: 'x' }
    expect(codes(d)).toEqual(['property_no_owner'])
    d.columns[2] = { role: 'property', typeId: '', of: 3, name: 'x' }
    expect(codes(d)).toEqual(['property_owner_invalid'])
    d.columns[2] = { role: 'property', typeId: '', of: 0, name: '  ' }
    expect(codes(d)).toEqual(['property_name'])
  })

  it('si la dueña deja de ser entidad, la propiedad deja de valer', () => {
    const d = base()
    d.columns[0] = { role: 'ignore', typeId: '', of: null, name: '' }
    expect(codes(d)).toContain('property_owner_invalid')
  })

  it('enlaces incompletos, de una columna consigo misma o hacia columnas que no son entidad', () => {
    const d = base()
    d.links = [
      { source: 0, target: null, label: '' },
      { source: 1, target: 1, label: '' },
      { source: 0, target: 3, label: '' },
    ]
    expect(validateDraft(d)).toEqual([
      { code: 'link_incomplete', link: 0 },
      { code: 'link_same', link: 1 },
      { code: 'link_not_entity', link: 2 },
    ])
  })
})

describe('plantillas', () => {
  const tpl = (id: string, columns: string[], updated_at: string): ImportTemplate => ({
    id,
    name: id,
    columns,
    updated_at,
    mapping: buildTableMapping(base()),
  })

  it('propone la que tiene exactamente las mismas columnas (la más reciente si hay varias)', () => {
    const list = [tpl('a', ['d', 'ip'], '2026-01-01'), tpl('b', ['d', 'ip', 'x'], '2026-02-01'), tpl('c', ['d', 'ip'], '2026-03-01')]
    expect(findTemplate(list, ['d', 'ip'])?.id).toBe('c')
    expect(findTemplate(list, ['d'])).toBeUndefined()
    expect(findTemplate(list, ['ip', 'd'])).toBeUndefined()
  })

  it('ida y vuelta: el borrador que sale del mapeo guardado es el original', () => {
    const d = base()
    d.links = [{ source: 0, target: 1, label: 'resuelve' }]
    d.columns[2]!.name = 'registrar'
    expect(draftFromMapping(buildTableMapping(d), 4)).toEqual(d)
  })

  it('descarta lo que no cabe si el fichero tiene menos columnas', () => {
    const d = base()
    d.links = [{ source: 0, target: 1, label: '' }]
    const small = draftFromMapping(buildTableMapping(d), 1)
    expect(small.columns).toHaveLength(1)
    expect(small.links).toEqual([])
  })
})

describe('.mtgx y nombres', () => {
  it('la propuesta de la API se conserva y lo que falta es rastro.Unknown', () => {
    const map = initialTypeMap({ 'x.A': 3, 'x.B': 1 }, { 'x.A': 'rastro.Domain' })
    expect(map).toEqual({ 'x.A': 'rastro.Domain', 'x.B': 'rastro.Unknown' })
    expect(buildMtgxMapping(map)).toEqual({ types: map })
  })

  it('el grafo nuevo se llama como el fichero, sin extensión ni ruta', () => {
    expect(graphNameOf('datos.2026.csv')).toBe('datos.2026')
    expect(graphNameOf('C:\\tmp\\caso.rastro')).toBe('caso')
    expect(graphNameOf('.csv')).toBe('.csv')
    expect(graphNameOf('x'.repeat(300) + '.csv')).toHaveLength(120)
  })
})
