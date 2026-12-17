import { afterEach, describe, expect, it } from 'vitest'
import { cycleLink, nearestInDirection } from './navigate'
import { useGraphStore } from './store'
import { FakeServer } from './sync/fakeServer'
import { entity } from './sync/testkit'
import { TYPES } from './testTypes'

const pts = [
  { id: 'c', x: 0, y: 0 },
  { id: 'r', x: 100, y: 10 },
  { id: 'r2', x: 300, y: 0 },
  { id: 'l', x: -80, y: -5 },
  { id: 'd', x: 5, y: 90 },
  { id: 'u', x: -5, y: -120 },
  { id: 'diag', x: 60, y: 140 },
]
const from = pts[0]!
const ref = { x: 0, y: 0 }

describe('navegación con flechas (vecino más cercano)', () => {
  it('cada flecha va al vecino más cercano de su lado (y hacia abajo en pantalla)', () => {
    expect(nearestInDirection(pts, from, 'right', ref)).toBe('r')
    expect(nearestInDirection(pts, from, 'left', ref)).toBe('l')
    expect(nearestInDirection(pts, from, 'down', ref)).toBe('d')
    expect(nearestInDirection(pts, from, 'up', ref)).toBe('u')
  })

  it('prefiere el que cae en el cono de 45° y, si no hay, el más cercano con la componente correcta', () => {
    const only = [from, { id: 'far', x: 50, y: 400 }]
    expect(nearestInDirection(only, from, 'right', ref)).toBe('far')
    expect(nearestInDirection([from], from, 'right', ref)).toBeNull()
    expect(nearestInDirection([from, { id: 'back', x: -10, y: 0 }], from, 'right', ref)).toBeNull()
  })

  it('sin origen, el nodo más cercano al centro; sin nodos, nada', () => {
    expect(nearestInDirection(pts, null, null, { x: 290, y: 0 })).toBe('r2')
    expect(nearestInDirection([], null, 'up', ref)).toBeNull()
  })
})

describe('[ y ] de enlace en enlace', () => {
  afterEach(() => useGraphStore.getState().close())

  async function open() {
    const server = new FakeServer()
    server.seed([entity('a'), entity('b'), entity('c')])
    await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    const st = useGraphStore.getState()
    st.linkBetween('a', 'b')
    st.linkBetween('c', 'a')
    await st.engine!.drain()
    return st
  }

  it('recorre los enlaces de la entidad activa en círculo y conserva la entidad activa', async () => {
    const st = await open()
    st.select(['a'])
    const ids = st.engine!.model.linkIdsOf('a').sort()
    expect(ids).toHaveLength(2)
    expect(cycleLink(1)).toBe(true)
    expect(useGraphStore.getState().linkSel).toEqual([ids[0]])
    expect(useGraphStore.getState().anchor).toBe('a')
    cycleLink(1)
    expect(useGraphStore.getState().linkSel).toEqual([ids[1]])
    cycleLink(1)
    expect(useGraphStore.getState().linkSel).toEqual([ids[0]])
    cycleLink(-1)
    expect(useGraphStore.getState().linkSel).toEqual([ids[1]])
  })

  it('sin entidad activa o sin enlaces no hace nada', async () => {
    const st = await open()
    expect(cycleLink(1)).toBe(false)
    st.select(['b'])
    st.engine!.model.removeLink(st.engine!.model.linkIdsOf('b')[0]!)
    expect(cycleLink(1)).toBe(false)
  })
})
