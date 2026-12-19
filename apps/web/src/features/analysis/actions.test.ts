import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import type { Link } from '../graph/sync/types'
import { TYPES } from '../graph/testTypes'
import { applyFilter, hideSelection, isolateSelection, markPath, search, selectRelation, showAll } from './actions'
import { useViewStore } from './viewStore'

const L = (id: string, s: string, t: string): Link => ({ id, source_id: s, target_id: t, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 })
const st = () => useGraphStore.getState()
const sorted = (x: string[]) => [...x].sort()

describe('acciones de análisis sobre el grafo abierto (F3a)', () => {
  beforeEach(async () => {
    useViewStore.getState().reset()
    const server = new FakeServer()
    server.seed(
      [entity('a', { value: 'alpha.com' }), entity('b', { value: 'beta.com' }), entity('c', { value: 'Café.org' }), entity('d', { type_id: 'rastro.IPv4Address', value: '192.0.2.1' })],
      [L('ab', 'a', 'b'), L('bc', 'b', 'c'), L('cd', 'c', 'd')],
    )
    await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
  })
  afterEach(() => st().close())

  it('seleccionar hijos, vecinos a 2 saltos, mismo tipo e invertir', () => {
    st().select(['b'])
    expect(selectRelation('children')).toBe(1)
    expect(st().selection).toEqual(['c'])
    st().select(['a'])
    selectRelation('neighbors', 2)
    expect(sorted(st().selection)).toEqual(['b', 'c'])
    st().select(['a'])
    selectRelation('sameType')
    expect(sorted(st().selection)).toEqual(['a', 'b', 'c'])
    selectRelation('invert')
    expect(st().selection).toEqual(['d'])
  })
  it('los saltos se acotan a 1..10 y lo oculto no se selecciona', () => {
    st().select(['a'])
    selectRelation('neighbors', 0)
    expect(st().selection).toEqual(['b'])
    useViewStore.getState().hide(['c'])
    st().select(['b'])
    selectRelation('neighbors', 99)
    expect(st().selection).toEqual(['a'])
  })
  it('el camino entre dos seleccionadas se marca; sin dos, no hace nada', () => {
    st().select(['a', 'd'])
    expect(markPath(false)).toBe(3)
    expect(useViewStore.getState().marked).toEqual({ reason: 'path', nodes: ['a', 'b', 'c', 'd'], links: ['ab', 'bc', 'cd'] })
    expect(markPath(true)).toBe(3)
    st().select(['d', 'a'])
    expect(markPath(true)).toBeNull()
    expect(useViewStore.getState().marked).toBeNull()
    st().select(['a'])
    expect(markPath(false)).toBeNull()
  })
  it('ocultar deselecciona; aislar y mostrar todo', () => {
    st().select(['a'])
    hideSelection()
    expect([...useViewStore.getState().hidden]).toEqual(['a'])
    expect(st().selection).toEqual([])
    st().select(['b', 'c'])
    isolateSelection()
    expect(sorted([...useViewStore.getState().hidden])).toEqual(['a', 'd'])
    showAll()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })
  it('buscar marca las coincidencias visibles', () => {
    expect(search('cafe')).toEqual(['c'])
    expect(useViewStore.getState().marked?.reason).toBe('search')
    expect(search('')).toEqual([])
    expect(useViewStore.getState().marked).toBeNull()
  })
  it('filtro: marca, selecciona, aísla y explica el error', () => {
    const f = { mode: 'and' as const, conds: [{ kind: 'type' as const, types: ['rastro.IPv4Address'] }] }
    expect(applyFilter(f, 'mark')).toEqual({ ok: true, count: 1 })
    expect(useViewStore.getState().marked?.nodes).toEqual(['d'])
    applyFilter(f, 'select')
    expect(st().selection).toEqual(['d'])
    applyFilter(f, 'isolate')
    expect(sorted([...useViewStore.getState().hidden])).toEqual(['a', 'b', 'c'])
    expect(applyFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: '[' }] }, 'mark')).toEqual({ ok: false, error: { index: 0, code: 'regex_invalid' } })
  })
})
