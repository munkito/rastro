import { describe, expect, it } from 'vitest'
import { newGraph } from './mirror'
import { selectInPolygon, selectInRect } from './selectArea'

describe('selección por área (F1-06)', () => {
  const g = newGraph()
  for (let i = 0; i < 100; i++) g.addNode(`n${i}`, { x: (i % 10) * 10, y: Math.floor(i / 10) * 10 })

  it('rectángulo: los nodos dentro, bordes incluidos', () => {
    expect(selectInRect(g, { x: 0, y: 0 }, { x: 20, y: 10 }).sort()).toEqual(['n0', 'n1', 'n10', 'n11', 'n12', 'n2'])
  })
  it('lazo: solo lo que cae dentro del polígono', () => {
    const ids = selectInPolygon(g, [{ x: -1, y: -1 }, { x: 25, y: -1 }, { x: -1, y: 25 }])
    expect(ids.sort()).toEqual(['n0', 'n1', 'n10', 'n11', 'n2', 'n20'])
  })
  it('un lazo de menos de 3 puntos no selecciona nada', () => {
    expect(selectInPolygon(g, [{ x: 0, y: 0 }, { x: 5, y: 5 }])).toEqual([])
  })
})
