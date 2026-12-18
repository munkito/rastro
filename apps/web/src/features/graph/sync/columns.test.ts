import { describe, expect, it } from 'vitest'
import { fromColumns } from './columns'
import type { ColumnsState } from './columns'

const base: ColumnsState = {
  version: 3,
  format: 'columns',
  entity_fields: ['id', 'type_id', 'value', 'x', 'y', 'properties', 'bookmark'],
  entities: [
    ['e1', 'rastro.Domain', 'a.com', 1.5, -2, { fqdn: 'a.com' }, null],
    ['e2', 'rastro.Domain', 'b.com', 0, 0, {}, 'green'],
  ],
  link_fields: ['id', 'source_id', 'target_id', 'label', 'color'],
  links: [['l1', 'e1', 'e2', 'dns', null]],
}

describe('fromColumns', () => {
  it('pasa las filas a objetos con los nombres de la respuesta', () => {
    const s = fromColumns(base)
    expect(s.version).toBe(3)
    expect(s.entities).toEqual([
      { id: 'e1', type_id: 'rastro.Domain', value: 'a.com', x: 1.5, y: -2, properties: { fqdn: 'a.com' }, bookmark: null },
      { id: 'e2', type_id: 'rastro.Domain', value: 'b.com', x: 0, y: 0, properties: {}, bookmark: 'green' },
    ])
    expect(s.links).toEqual([{ id: 'l1', source_id: 'e1', target_id: 'e2', label: 'dns', color: null }])
  })

  it('un grafo vacío da listas vacías', () => {
    expect(fromColumns({ ...base, entities: [], links: [] })).toEqual({ version: 3, entities: [], links: [] })
  })

  it('un campo nuevo del servidor llega tal cual', () => {
    const s = fromColumns({ ...base, link_fields: [...base.link_fields, 'nuevo'], links: [['l1', 'e1', 'e2', '', null, 7]] })
    expect(s.links[0]).toMatchObject({ id: 'l1', nuevo: 7 })
  })

  it('un nombre de campo como __proto__ no cambia el prototipo', () => {
    const s = fromColumns({ ...base, entity_fields: ['id', '__proto__'], entities: [['e1', { polluted: true }]] })
    expect(({} as Record<string, unknown>).polluted).toBeUndefined()
    expect(s.entities[0]!.id).toBe('e1')
  })

  it('rechaza filas con otra longitud y formatos desconocidos', () => {
    expect(() => fromColumns({ ...base, entities: [['e1', 'rastro.Domain']] })).toThrow(/fila 0 de entities/)
    expect(() => fromColumns({ ...base, links: [null as unknown as unknown[]] })).toThrow(/fila 0 de links/)
    expect(() => fromColumns({ ...base, format: 'objects' as 'columns' })).toThrow(/formato/)
    expect(() => fromColumns({ ...base, entities: undefined as unknown as unknown[][] })).toThrow(/entities/)
  })
})
