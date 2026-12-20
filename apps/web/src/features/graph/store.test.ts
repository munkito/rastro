import { afterEach, describe, expect, it } from 'vitest'
import { FakeServer } from './sync/fakeServer'
import { entity } from './sync/testkit'
import { useGraphStore } from './store'
import { TYPES } from './testTypes'

async function openStore(readOnly = false) {
  const server = new FakeServer()
  server.seed([entity('a', { x: 1, y: 2 }), entity('b', { x: 5, y: 6 })])
  await useGraphStore.getState().open({ transport: server, types: TYPES, icons: { 'rastro.Domain': 'data:x' }, readOnly })
  return server
}
const st = () => useGraphStore.getState()

describe('store del grafo', () => {
  afterEach(() => st().close())

  it('carga el estado y lo refleja en graphology con color de categoría e icono', async () => {
    await openStore()
    expect(st().phase).toBe('ready')
    expect(st().graph.order).toBe(2)
    expect(st().graph.getNodeAttributes('a')).toMatchObject({ x: 1, y: 2, color: '#3b82f6', image: 'data:x', opacity: 1, label: 'a' })
  })

  it('un alta se ve provisional y atenuada, y la selección pasa al id definitivo', async () => {
    const server = await openStore()
    const tmp = st().create('rastro.Domain', 10, 20)!
    expect(st().selection).toEqual([tmp])
    expect(st().graph.getNodeAttribute(tmp, 'opacity')).toBeLessThan(1)
    expect(st().graph.getNodeAttribute(tmp, 'label')).toBe('ejemplo.com')
    expect(st().graph.getNodeAttribute(tmp, 'x')).toBe(10)
    await st().engine!.drain()
    const def = [...server.entities.keys()].find((k) => k !== 'a' && k !== 'b')!
    expect(st().graph.hasNode(tmp)).toBe(false)
    expect(st().graph.getNodeAttribute(def, 'opacity')).toBe(1)
    expect(st().selection).toEqual([def])
  })

  it('si el alta se fusiona con una existente, la selección acaba en la existente', async () => {
    // el servidor ya tiene una entidad Domain con ese valor normalizado
    const server = new FakeServer()
    server.seed([entity('x', { value: 'ejemplo.com', value_norm: 'ejemplo.com' })])
    await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    const t2 = st().create('rastro.Domain', 0, 0)!
    await st().engine!.drain()
    expect(st().selection).toEqual(['x'])
    expect(st().graph.hasNode(t2)).toBe(false)
  })

  it('edita el valor, borra, enlaza y fija', async () => {
    const server = await openStore()
    st().select(['a'])
    st().startEdit('a')
    expect(st().editing).toBe('a')
    st().setValue('a', 'nuevo.com')
    expect(st().editing).toBeNull()
    expect(st().graph.getNodeAttribute('a', 'label')).toBe('nuevo.com')
    expect(st().graph.getNodeAttribute('a', 'opacity')).toBeLessThan(1)
    await st().engine!.drain()
    expect(server.entities.get('a')?.value).toBe('nuevo.com')

    st().select(['a', 'b'])
    st().linkSelected()
    await st().engine!.drain()
    expect(server.links.size).toBe(1)
    expect(st().graph.size).toBe(1)

    st().select(['a'])
    st().togglePin()
    await st().engine!.drain()
    expect(server.entities.get('a')?.pinned).toBe(true)

    st().deleteSelection()
    expect(st().graph.hasNode('a')).toBe(false)
    expect(st().selection).toEqual([])
    await st().engine!.drain()
    expect(server.entities.has('a')).toBe(false)
    expect(server.links.size).toBe(0)
    await st().engine!.undo()
    expect(st().graph.hasNode('a')).toBe(true)
    expect(st().graph.size).toBe(1)
  })

  it('setValue con el mismo valor o vacío no envía nada', async () => {
    const server = await openStore()
    st().setValue('a', 'a')
    st().setValue('a', '   ')
    await st().engine!.drain()
    expect(server.posts).toHaveLength(0)
  })

  it('en solo lectura no se puede cambiar nada', async () => {
    const server = await openStore(true)
    expect(st().create('rastro.Domain', 0, 0)).toBeNull()
    st().select(['a'])
    st().deleteSelection()
    st().startEdit('a')
    expect(st().editing).toBeNull()
    expect(st().graph.hasNode('a')).toBe(true)
    expect(server.posts).toHaveLength(0)
  })

  it('selección: reemplazar, añadir y alternar', async () => {
    await openStore()
    st().select(['a'])
    st().select(['b'], 'add')
    expect(st().selection).toEqual(['a', 'b'])
    st().select(['a'], 'toggle')
    expect(st().selection).toEqual(['b'])
  })

  it('el aviso de pegado separa las entidades nuevas de las fundidas con existentes', async () => {
    const server = new FakeServer()
    server.seed([entity('x', { value: 'ejemplo.com', value_norm: 'ejemplo.com' })])
    await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    await st().pasteText('ejemplo.com\n192.0.2.9\nejemplo.org', { x: 0, y: 0 })
    expect(st().notice).toMatchObject({ code: 'pasted', created: 3, merged: 0 })
    await st().engine!.drain()
    expect(st().notice).toMatchObject({ code: 'pasted', created: 2, merged: 1, duplicates: 0, ignored: 0 })
  })

  it('el modo selección es un ajuste del almacén y la entidad activa es la última marcada', async () => {
    await openStore()
    expect(st().selectMode).toBe(false)
    st().setSelectMode(true)
    expect(st().selectMode).toBe(true)
    st().select(['a', 'b'])
    expect(st().anchor).toBe('b')
    st().select(['b'], 'toggle')
    expect(st().anchor).toBe('a')
    st().select([])
    expect(st().anchor).toBeNull()
  })
})

describe('pegado que se aparta para no tapar entidades', () => {
  const st = () => useGraphStore.getState()
  afterEach(() => st().close())
  const open = async (x: number, y: number) => {
    const server = new FakeServer()
    server.seed([entity('x', { value: 'ya.example', value_norm: 'ya.example', x, y })])
    await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
  }

  it('si el centro está ocupado, pide al lienzo encuadrar lo pegado', async () => {
    await open(0, 0)
    // una sola entidad cae justo en el centro, encima de la que ya estaba
    await st().pasteText('192.0.2.9', { x: 0, y: 0 })
    const req = st().focusRequest
    expect(req?.ids).toHaveLength(1)
    expect(req?.ids).toEqual(st().selection)
  })

  it('si el centro está libre, la cámara no se mueve', async () => {
    await open(5000, 5000)
    await st().pasteText('192.0.2.9\nejemplo.org', { x: 0, y: 0 })
    expect(st().focusRequest).toBeNull()
  })
})
