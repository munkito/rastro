import { afterEach, describe, expect, it } from 'vitest'
import { DETECT_TYPES } from './paste/detectFixtures'
import { useGraphStore } from './store'
import { FakeServer } from './sync/fakeServer'
import { entity } from './sync/testkit'
import type { Link } from './sync/types'

const st = () => useGraphStore.getState()
const link = (id: string, a: string, b: string): Link => ({
  id, source_id: a, target_id: b, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1,
})

async function open(readOnly = false) {
  const server = new FakeServer()
  server.seed([entity('a'), entity('b'), entity('c', { pinned: true })], [link('l1', 'a', 'b'), link('l2', 'b', 'c')])
  await st().open({ transport: server, types: DETECT_TYPES, icons: {}, readOnly })
  return server
}

describe('selección y edición (B4)', () => {
  afterEach(() => st().close())

  it('selectAll toma entidades y enlaces; seleccionar entidades suelta los enlaces', async () => {
    await open()
    st().selectAll()
    expect(st().selection).toHaveLength(3)
    expect(st().linkSel).toHaveLength(2)
    st().select(['a'])
    expect(st().linkSel).toEqual([])
    st().selectLinks(['l1'])
    expect(st().selection).toEqual([])
    st().selectLinks(['l2'], 'toggle')
    expect(st().linkSel).toEqual(['l1', 'l2'])
  })

  it('borrar la selección quita los enlaces marcados sin pedir los que caen con su entidad', async () => {
    const server = await open()
    st().select(['a'])
    st().selectLinks(['l1', 'l2'], 'add')
    st().deleteSelection()
    await st().engine!.drain()
    expect([...server.entities.keys()].sort()).toEqual(['b', 'c'])
    expect(server.links.size).toBe(0)
    expect(st().linkSel).toEqual([])
  })

  it('patchEntities cambia varias a la vez, con un solo deshacer, y es un no-op si no hay cambio', async () => {
    const server = await open()
    st().patchEntities(['a', 'b'], { bookmark: 'red', weight: 40 })
    await st().engine!.drain()
    expect(server.entities.get('b')).toMatchObject({ bookmark: 'red', weight: 40 })
    const posts = server.posts.length
    st().patchEntities(['a', 'b'], { bookmark: 'red' })
    await st().engine!.drain()
    expect(server.posts.length).toBe(posts)
    await st().engine!.undo()
    expect(server.entities.get('a')!.bookmark).toBeNull()
  })

  it('patchLinks cambia dirección, estilo, grosor y color', async () => {
    const server = await open()
    st().patchLinks(['l1'], { direction: 'both', style: 'dashed', thickness: 4, color: '#aabbcc', label: 'x' })
    await st().engine!.drain()
    expect(server.links.get('l1')).toMatchObject({ direction: 'both', style: 'dashed', thickness: 4, color: '#aabbcc', label: 'x' })
    expect(st().graph.getEdgeAttributes('l1')).toMatchObject({ head: 'arrow', tail: 'arrow', color: '#aabbcc' })
  })

  it('una entidad fijada no se mueve al arrastrarla y avisa; una suelta sí', async () => {
    await open()
    expect(st().moveNode('c', 99, 99)).toBe(false)
    expect(st().engine!.model.entities.get('c')).toMatchObject({ x: 0, y: 0 })
    expect(st().notice).toMatchObject({ code: 'pinned' })
    expect(st().moveNode('a', 5, 6)).toBe(true)
    expect(st().engine!.model.entities.get('a')).toMatchObject({ x: 5, y: 6 })
    expect(st().graph.getNodeAttribute('c', 'pinned')).toBe(true)
  })

  it('el bookmark pinta aro de su color en el nodo', async () => {
    await open()
    st().patchEntities(['a'], { bookmark: 'green' })
    expect(st().graph.getNodeAttribute('a', 'ring')).toBe('#30a46c')
    st().patchEntities(['a'], { bookmark: null })
    expect(st().graph.hasNodeAttribute('a', 'ring')).toBe(false)
  })

  it('en solo lectura no se edita', async () => {
    const server = await open(true)
    st().patchEntities(['a'], { weight: 9 })
    st().patchLinks(['l1'], { label: 'x' })
    await st().engine!.drain()
    expect(server.posts).toHaveLength(0)
  })
})
