import { beforeEach, describe, expect, it } from 'vitest'
import { useViewStore } from './viewStore'

const st = () => useViewStore.getState()

describe('estado de la vista (F3a-03)', () => {
  beforeEach(() => st().reset())
  it('ocultar acumula y mostrar todo lo vacía', () => {
    st().hide(['a'])
    st().hide(['b', 'a'])
    expect([...st().hidden].sort()).toEqual(['a', 'b'])
    st().showAll()
    expect(st().hidden.size).toBe(0)
  })
  it('aislar oculta todo menos lo pedido, y sustituye lo oculto antes', () => {
    st().hide(['c'])
    st().isolate(['a', 'b', 'c'], ['c'])
    expect([...st().hidden].sort()).toEqual(['a', 'b'])
  })
  it('una marca vacía equivale a quitarla', () => {
    st().mark({ reason: 'search', nodes: [], links: [] })
    expect(st().marked).toBeNull()
    st().mark({ reason: 'path', nodes: ['a'], links: [] })
    expect(st().marked?.reason).toBe('path')
  })
})
