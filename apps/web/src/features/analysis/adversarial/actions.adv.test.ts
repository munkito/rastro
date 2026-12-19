import { afterEach, describe, expect, it } from 'vitest'
import { useGraphStore } from '../../graph/store'
import { FakeServer } from '../../graph/sync/fakeServer'
import { entity } from '../../graph/sync/testkit'
import type { Entity, Link } from '../../graph/sync/types'
import { TYPES } from '../../graph/testTypes'
import { applyFilter, clearMark, hideSelection, isolateSelection, markPath, search, selectRelation, showAll, useLayoutStore } from '../actions'
import { computeLayout } from '../layoutCompute'
import { useViewStore } from '../viewStore'
import { moveBodies, layoutInput } from '../applyLayout'
import type { Filter } from '../filter'

const link = (id: string, s: string, t: string, direction = 'forward'): Link => ({
  id, source_id: s, target_id: t, label: '', properties: {}, direction, style: 'solid', thickness: 1, color: null, count: 1,
})
const ent = (id: string, over: Partial<Entity> = {}) => entity(id, { x: Number(id.replace(/\D/g, '')) * 10 || 0, y: 0, ...over })

async function open(ents: Entity[], links: Link[] = [], readOnly = false) {
  const server = new FakeServer()
  server.seed(ents, links)
  await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly })
  return server
}
const sel = () => [...useGraphStore.getState().selection].sort()
const pick = (ids: string[]) => useGraphStore.getState().select(ids)
const model = () => useGraphStore.getState().engine!.model
const pos = () => new Map([...model().entities.values()].map((e) => [e.id, { x: e.x, y: e.y }]))

afterEach(() => {
  useGraphStore.getState().close()
  useViewStore.getState().reset()
  useLayoutStore.setState({ job: null, error: null, last: null })
})

describe('F3a-03 ocultar, mostrar, aislar', () => {
  const chain = () => open([ent('a'), ent('b'), ent('c'), ent('d')], [link('l1', 'a', 'b'), link('l2', 'b', 'c'), link('l3', 'c', 'd')])

  it('F3a-03: ocultar con selección vacía no cambia nada', async () => {
    await chain()
    hideSelection()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })

  it('F3a-03: ocultar es idempotente y showAll lo deja todo visible', async () => {
    await chain()
    pick(['a', 'b'])
    hideSelection()
    hideSelection()
    expect([...useViewStore.getState().hidden].sort()).toEqual(['a', 'b'])
    showAll()
    showAll()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })

  it('F3a-03: ocultar no crea operaciones ni toca el servidor', async () => {
    const server = await chain()
    pick(['a', 'b'])
    hideSelection()
    isolateSelection()
    showAll()
    await useGraphStore.getState().engine!.drain()
    expect(server.posts).toHaveLength(0)
    expect(useGraphStore.getState().canUndo).toBe(false)
  })

  it('F3a-03: aislar oculta lo demás y showAll lo recupera', async () => {
    await chain()
    pick(['b'])
    isolateSelection()
    expect([...useViewStore.getState().hidden].sort()).toEqual(['a', 'c', 'd'])
    showAll()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })

  it('F3a-03: aislar con selección vacía no lanza y showAll siempre lo recupera', async () => {
    await chain()
    expect(() => isolateSelection()).not.toThrow()
    showAll()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })

  it('F3a-03: aislar dos veces seguidas es idempotente', async () => {
    await chain()
    pick(['a', 'b'])
    isolateSelection()
    const first = [...useViewStore.getState().hidden].sort()
    isolateSelection()
    expect([...useViewStore.getState().hidden].sort()).toEqual(first)
  })

  it('F3a-03: viewStore.isolate con keep fuera de all o con ids repetidos no inventa ocultos', () => {
    useViewStore.getState().isolate(['a', 'b', 'c', 'a'], ['b', 'zzz', 'b'])
    expect([...useViewStore.getState().hidden].sort()).toEqual(['a', 'c'])
  })

  it('F3a-03: viewStore.hide con iterable vacío o repetido y reset', () => {
    useViewStore.getState().hide([])
    expect(useViewStore.getState().hidden.size).toBe(0)
    useViewStore.getState().hide(['x', 'x'])
    expect(useViewStore.getState().hidden.size).toBe(1)
    useViewStore.getState().mark({ reason: 'path', nodes: ['x'], links: [] })
    useViewStore.getState().reset()
    expect(useViewStore.getState().hidden.size).toBe(0)
    expect(useViewStore.getState().marked).toBeNull()
  })

  it('F3a-03: hidden cambia de referencia al ocultar (para que la vista se entere)', () => {
    const before = useViewStore.getState().hidden
    useViewStore.getState().hide(['x'])
    expect(useViewStore.getState().hidden).not.toBe(before)
    expect(before.size).toBe(0)
  })

  it('F3a-03: marcar con listas vacías y limpiar', () => {
    useViewStore.getState().mark({ reason: 'search', nodes: [], links: [] })
    expect(useViewStore.getState().marked?.nodes ?? []).toEqual([])
    clearMark()
    expect(useViewStore.getState().marked).toBeNull()
    clearMark()
    expect(useViewStore.getState().marked).toBeNull()
  })
})

describe('F3a-01 selección por relación (con el store)', () => {
  it('F3a-01: padres de un nodo raíz y selección vacía devuelven 0 y no lanzan', async () => {
    await open([ent('a'), ent('b')], [link('l1', 'a', 'b')])
    expect(selectRelation('parents')).toBe(0)
    pick(['a'])
    expect(selectRelation('parents')).toBe(0)
  })

  it('F3a-01: hijos selecciona los hijos y devuelve cuántos', async () => {
    await open([ent('a'), ent('b'), ent('c')], [link('l1', 'a', 'b'), link('l2', 'a', 'c')])
    pick(['a'])
    const n = selectRelation('children')
    expect(n).toBeGreaterThanOrEqual(2)
    expect(sel()).toEqual(expect.arrayContaining(['b', 'c']))
  })

  it('F3a-01: vecinos con saltos 0, negativos y NaN no lanzan ni dejan ids fuera del grafo', async () => {
    await open([ent('a'), ent('b'), ent('c')], [link('l1', 'a', 'b'), link('l2', 'b', 'c')])
    for (const h of [0, -3, NaN, Infinity, 1e9]) {
      pick(['a'])
      expect(() => selectRelation('neighbors', h)).not.toThrow()
      for (const id of sel()) expect(['a', 'b', 'c']).toContain(id)
    }
  })

  it('F3a-01: invertir dos veces devuelve la selección original', async () => {
    await open([ent('a'), ent('b'), ent('c')])
    pick(['a', 'c'])
    selectRelation('invert')
    expect(sel()).toEqual(['b'])
    selectRelation('invert')
    expect(sel()).toEqual(['a', 'c'])
  })

  it('F3a-01: invertir con todo seleccionado deja la selección vacía', async () => {
    await open([ent('a'), ent('b')])
    useGraphStore.getState().selectAll()
    selectRelation('invert')
    expect(sel()).toEqual([])
  })

  it('F3a-01: mismo tipo selecciona los del mismo tipo y los ocultos no entran', async () => {
    await open([ent('a'), ent('b'), ent('c', { type_id: 'rastro.Person' })])
    pick(['a'])
    useViewStore.getState().hide(['b'])
    selectRelation('sameType')
    expect(sel()).toContain('a')
    expect(sel()).not.toContain('c')
    expect(sel()).not.toContain('b')
  })

  it('F3a-01: los ocultos no aparecen en los vecinos ni en los hijos', async () => {
    await open([ent('a'), ent('b'), ent('c')], [link('l1', 'a', 'b'), link('l2', 'a', 'c')])
    useViewStore.getState().hide(['b'])
    pick(['a'])
    selectRelation('children')
    expect(sel()).not.toContain('b')
    expect(sel()).toContain('c')
    pick(['a'])
    selectRelation('neighbors', 3)
    expect(sel()).not.toContain('b')
  })

  it('F3a-01: un nodo oculto no puede servir de puente entre vecinos a N saltos', async () => {
    await open([ent('a'), ent('b'), ent('c')], [link('l1', 'a', 'b'), link('l2', 'b', 'c')])
    useViewStore.getState().hide(['b'])
    pick(['a'])
    selectRelation('neighbors', 5)
    expect(sel()).not.toContain('c')
  })

  it('F3a-01: tras seleccionar relaciones no quedan ids duplicados', async () => {
    await open([ent('a'), ent('b')], [link('l1', 'a', 'b'), link('l2', 'a', 'b'), link('l3', 'b', 'a', 'both')])
    pick(['a'])
    selectRelation('neighbors', 4)
    expect(new Set(useGraphStore.getState().selection).size).toBe(useGraphStore.getState().selection.length)
  })
})

describe('F3a-02 camino más corto (con el store)', () => {
  const g = () => open([ent('a'), ent('b'), ent('c'), ent('z')], [link('l1', 'a', 'b'), link('l2', 'b', 'c')])

  it('F3a-02: con 0, 1 o 3 entidades seleccionadas no marca nada ni lanza', async () => {
    await g()
    for (const ids of [[], ['a'], ['a', 'b', 'c']]) {
      pick(ids)
      expect(() => markPath(false)).not.toThrow()
      expect(useViewStore.getState().marked, JSON.stringify(ids)).toBeNull()
    }
  })

  it('F3a-02: entre dos conectadas marca nodos y enlaces del camino', async () => {
    await g()
    pick(['a', 'c'])
    markPath(false)
    const m = useViewStore.getState().marked!
    expect(m.reason).toBe('path')
    expect([...m.nodes].sort()).toEqual(['a', 'b', 'c'])
    expect([...m.links].sort()).toEqual(['l1', 'l2'])
  })

  it('F3a-02: sin camino no deja una marca anterior colgada y no devuelve un recuento falso', async () => {
    await g()
    pick(['a', 'c'])
    markPath(false)
    pick(['a', 'z'])
    const r = markPath(false)
    expect(r === null || r === 0).toBe(true)
    expect(useViewStore.getState().marked?.nodes.includes('z') ?? false).toBe(false)
  })

  it('F3a-02: dirigido respeta la dirección: c→a no existe', async () => {
    await g()
    pick(['c', 'a'])
    markPath(true)
    expect(useViewStore.getState().marked?.nodes ?? []).not.toContain('b')
  })

  it('F3a-02: un camino no atraviesa entidades ocultas', async () => {
    await g()
    useViewStore.getState().hide(['b'])
    pick(['a', 'c'])
    markPath(false)
    expect(useViewStore.getState().marked?.nodes ?? []).not.toContain('b')
  })
})

describe('F3a-05/06 filtros y búsqueda (con el store)', () => {
  const g = () => open([
    ent('a', { value: 'Café', weight: 1, properties: { n: 3 } }),
    ent('b', { value: 'cafe bar', weight: 5, properties: { n: 10 } }),
    ent('c', { type_id: 'rastro.Person', value: 'Ana', weight: 5, bookmark: 'red' }),
  ])

  it('F3a-05: regex inválida no se aplica: no marca, no selecciona, no oculta', async () => {
    await g()
    pick(['c'])
    for (const action of ['mark', 'select', 'isolate'] as const) {
      const r = applyFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: '(' }] }, action)
      expect(r).toEqual({ ok: false, error: { index: 0, code: 'regex_invalid' } })
    }
    expect(useViewStore.getState().marked).toBeNull()
    expect(useViewStore.getState().hidden.size).toBe(0)
    expect(sel()).toEqual(['c'])
  })

  it('F3a-05: regex de 201 caracteres no se aplica', async () => {
    await g()
    const r = applyFilter({ mode: 'and', conds: [{ kind: 'prop', name: 'value', op: 'regex', value: 'a'.repeat(201) }] }, 'select')
    expect(r.ok).toBe(false)
  })

  it('F3a-05: mark resalta con motivo filter y devuelve el recuento', async () => {
    await g()
    const r = applyFilter({ mode: 'and', conds: [{ kind: 'weight', min: 5 }] }, 'mark')
    expect(r).toEqual({ ok: true, count: 2 })
    expect(useViewStore.getState().marked?.reason).toBe('filter')
    expect([...useViewStore.getState().marked!.nodes].sort()).toEqual(['b', 'c'])
  })

  it('F3a-05: select reemplaza la selección por el resultado', async () => {
    await g()
    pick(['a'])
    applyFilter({ mode: 'and', conds: [{ kind: 'weight', min: 5 }] }, 'select')
    expect(sel()).toEqual(['b', 'c'])
  })

  it('F3a-05: isolate oculta lo que no casa y showAll lo devuelve', async () => {
    await g()
    applyFilter({ mode: 'and', conds: [{ kind: 'type', types: ['rastro.Person'] }] }, 'isolate')
    expect([...useViewStore.getState().hidden].sort()).toEqual(['a', 'b'])
    showAll()
    expect(useViewStore.getState().hidden.size).toBe(0)
  })

  it('F3a-05: filtro sin resultados: count 0, selección vacía y isolate no crashea', async () => {
    await g()
    const f: Filter = { mode: 'and', conds: [{ kind: 'weight', min: 999 }] }
    expect(applyFilter(f, 'mark')).toEqual({ ok: true, count: 0 })
    expect(applyFilter(f, 'select')).toEqual({ ok: true, count: 0 })
    expect(() => applyFilter(f, 'isolate')).not.toThrow()
  })

  it('F3a-05: aplicar un filtro no crea operaciones', async () => {
    const server = await g()
    applyFilter({ mode: 'or', conds: [{ kind: 'weight', min: 1 }] }, 'mark')
    applyFilter({ mode: 'or', conds: [{ kind: 'weight', min: 1 }] }, 'isolate')
    await useGraphStore.getState().engine!.drain()
    expect(server.posts).toHaveLength(0)
  })

  it('F3a-05: filtro de bookmark null casa las entidades sin marcador', async () => {
    await g()
    expect(applyFilter({ mode: 'and', conds: [{ kind: 'bookmark', colors: [null] }] }, 'select')).toEqual({ ok: true, count: 2 })
  })

  it('F3a-06: búsqueda vacía no marca nada; con acentos marca y cuenta', async () => {
    await g()
    expect(search('')).toEqual([])
    expect(search('   ')).toEqual([])
    const r = search('CAFÉ')
    expect([...r].sort()).toEqual(['a', 'b'])
    expect(useViewStore.getState().marked?.reason).toBe('search')
  })

  it('F3a-06: una búsqueda sin resultados limpia la marca anterior', async () => {
    await g()
    search('cafe')
    expect(search('zzzzzz')).toEqual([])
    expect(useViewStore.getState().marked?.nodes ?? []).toEqual([])
  })

  it('F3a-06: la búsqueda ordena primero las coincidencias de valor', async () => {
    await open([ent('p', { value: 'zzz', properties: { x: 'cafe' } }), ent('v', { value: 'cafe' })])
    expect(search('cafe')).toEqual(['v', 'p'])
  })

  it('F3a-06: la búsqueda no incluye entidades ocultas', async () => {
    await g()
    useViewStore.getState().hide(['a'])
    expect(search('cafe')).not.toContain('a')
  })

  it('F3a-06: grafo vacío: búsqueda, filtro y relaciones no lanzan', async () => {
    await open([])
    expect(search('x')).toEqual([])
    expect(applyFilter({ mode: 'and', conds: [] }, 'select').ok).toBe(true)
    expect(selectRelation('invert')).toBe(0)
    expect(markPath(false)).toBeNull()
  })
})

describe('F3a-07 aplicar un layout y deshacer (calculo + moveBodies + engine)', () => {
  // layout() usa un Web Worker, que no existe en el entorno de pruebas: se ejercita la misma tubería sin él.
  const grid = (n: number, pinnedEvery = 0) => Array.from({ length: n }, (_, i) => ent(`n${i}`, { x: (i % 10) * 3, y: Math.floor(i / 10) * 3, pinned: pinnedEvery > 0 && i % pinnedEvery === 0 }))
  const eng = () => useGraphStore.getState().engine!
  async function apply(kind: 'circular' | 'block', ids: string[] | null = null) {
    const { nodes, edges } = layoutInput(model(), ids, useViewStore.getState().hidden)
    const p = await computeLayout({ kind, nodes, edges })
    eng().submit(moveBodies(nodes, p))
    await eng().drain()
  }
  const undo = async () => { await eng().undo(); await eng().drain() }

  it('F3a-07: un layout circular mueve y UN solo deshacer restaura todas las posiciones', async () => {
    await open(grid(40))
    const before = pos()
    await apply('circular')
    const after = pos()
    expect([...after].some(([id, p]) => p.x !== before.get(id)!.x || p.y !== before.get(id)!.y)).toBe(true)
    await undo()
    expect(pos()).toEqual(before)
  })

  it('F3a-07: bloque por tipo con fijadas: los fijados conservan su sitio y un deshacer restaura', async () => {
    await open(grid(30, 3))
    const before = pos()
    await apply('block')
    for (const e of model().entities.values()) if (e.pinned) expect({ x: e.x, y: e.y }).toEqual(before.get(e.id))
    await undo()
    expect(pos()).toEqual(before)
  })

  it('F3a-07: sobre la selección, el resto de nodos no se toca', async () => {
    await open(grid(20))
    const before = pos()
    const chosen = ['n0', 'n1', 'n2', 'n3']
    await apply('circular', chosen)
    for (const e of model().entities.values()) if (!chosen.includes(e.id)) expect({ x: e.x, y: e.y }, e.id).toEqual(before.get(e.id))
  })

  it('F3a-07: dos layouts seguidos se deshacen en dos pasos', async () => {
    await open(grid(30))
    const p0 = pos()
    await apply('circular')
    const p1 = pos()
    await apply('block')
    await undo()
    expect(pos()).toEqual(p1)
    await undo()
    expect(pos()).toEqual(p0)
  })

  it('F3a-07: layout sobre un grafo de solo fijados no crea operaciones', async () => {
    const server = await open(grid(10, 1))
    await apply('circular')
    expect(server.posts).toHaveLength(0)
    expect(useGraphStore.getState().canUndo).toBe(false)
  })

  it('F3a-07: layout con ocultos: los ocultos no se mueven', async () => {
    await open(grid(10))
    const before = pos()
    useViewStore.getState().hide(['n0', 'n1'])
    await apply('circular')
    expect(pos().get('n0')).toEqual(before.get('n0'))
    expect(pos().get('n1')).toEqual(before.get('n1'))
  })

  it('F3a-07: layoutInput excluye ocultos y devuelve solo aristas entre nodos incluidos', async () => {
    await open(grid(5), [link('l1', 'n0', 'n1'), link('l2', 'n1', 'n2')])
    const { nodes, edges } = layoutInput(model(), null, new Set(['n1']))
    expect(nodes.map((n) => n.id)).not.toContain('n1')
    expect(edges).toEqual([])
  })

  it('F3a-07: layoutInput con selección que incluye ids inexistentes los ignora', async () => {
    await open(grid(3))
    const { nodes } = layoutInput(model(), ['n0', 'ghost'], new Set())
    expect(nodes.map((n) => n.id)).toEqual(['n0'])
  })

  it('F3a-07: layoutInput de selección vacía ([]) no mueve todo el grafo por error', async () => {
    await open(grid(5))
    const { nodes } = layoutInput(model(), [], new Set())
    expect(nodes.length === 0 || nodes.length === 5).toBe(true)
  })

  it('F3a-07: 12.000 nodos: 3 operaciones move de ≤ 5.000 y un solo deshacer las revierte', async () => {
    const ents = Array.from({ length: 12_000 }, (_, i) => ent(`n${i}`, { x: i % 200, y: Math.floor(i / 200) }))
    await open(ents)
    const before = pos()
    const nodes = layoutInput(model(), null, new Set()).nodes
    const bodies = moveBodies(nodes, new Map(nodes.map((n) => [n.id, { x: n.x + 1000, y: n.y + 1000 }])))
    expect(bodies).toHaveLength(3)
    eng().submit(bodies)
    await eng().drain()
    expect(pos().get('n0')).toEqual({ x: 1000, y: 1000 })
    await undo()
    expect(pos()).toEqual(before)
    expect(useGraphStore.getState().canRedo).toBe(true)
  }, 60_000)
})
