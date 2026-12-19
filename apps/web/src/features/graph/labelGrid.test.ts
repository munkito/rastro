import { describe, expect, it } from 'vitest'
import { installUnboundedLabelGrid, LABEL_GRID_CELL, LABELS_MAX_IN_VIEW, UnboundedLabelGrid } from './labelGrid'
import { gridPositions, MIN_SPACING } from './paste/detect'

describe('rejilla de etiquetas', () => {
  it('no es mayor que la separación mínima del pegado', () => {
    expect(LABEL_GRID_CELL).toBeLessThanOrEqual(MIN_SPACING)
  })

  it('dos entidades pegadas nunca comparten celda de etiqueta a zoom 1', () => {
    const cell = (p: { x: number; y: number }) => `${Math.floor(p.x / LABEL_GRID_CELL)},${Math.floor(p.y / LABEL_GRID_CELL)}`
    for (const n of [2, 8, 9, 30]) {
      const pts = gridPositions(n, 37, 53)
      expect(new Set(pts.map(cell)).size).toBe(n)
    }
  })
})

describe('UnboundedLabelGrid', () => {
  const grid = (cell = 100) => {
    const g = new UnboundedLabelGrid()
    g.resizeAndClear({ width: 800, height: 600 }, cell)
    return g
  }

  it('da etiqueta a nodos lejos del lienzo de zoom 1 (incluidas coordenadas negativas)', () => {
    const g = grid()
    g.add('lejos', 10, { x: 25_000, y: -18_000 })
    g.add('cerca', 10, { x: 50, y: 50 })
    g.organize()
    expect(g.getLabelsToDisplay(0.1, 0.35, { x1: 24_900, y1: -18_100, x2: 25_100, y2: -17_900 })).toEqual(['lejos'])
  })

  it('a zoom 1 deja una etiqueta por celda: la del nodo más grande', () => {
    const g = grid()
    g.add('b', 5, { x: 10, y: 10 })
    g.add('a', 9, { x: 20, y: 20 })
    g.add('c', 5, { x: 150, y: 10 })
    g.organize()
    expect(g.getLabelsToDisplay(1, 0.35, { x1: 0, y1: 0, x2: 800, y2: 600 }).sort()).toEqual(['a', 'c'])
  })

  it('al acercar, más etiquetas por celda', () => {
    const g = grid()
    for (let i = 0; i < 5; i++) g.add(`n${i}`, 5, { x: i, y: i })
    g.organize()
    expect(g.getLabelsToDisplay(0.25, 0.35, { x1: 0, y1: 0, x2: 50, y2: 50 })).toHaveLength(5)
  })

  it('con el zoom muy lejano recorre solo las celdas ocupadas y respeta la vista', () => {
    const g = grid(10)
    g.add('dentro', 5, { x: 5, y: 5 })
    g.add('fuera', 5, { x: 1e7, y: 1e7 })
    g.organize()
    expect(g.getLabelsToDisplay(20, 0.35, { x1: -1e6, y1: -1e6, x2: 1e6, y2: 1e6 })).toEqual(['dentro'])
    expect(g.getLabelsToDisplay(20, 0.35).sort()).toEqual(['dentro', 'fuera'])
  })
})

describe('installUnboundedLabelGrid', () => {
  it('pone la rejilla sin límites también cuando sigma la recrea al vaciar el grafo', () => {
    class Original {}
    const renderer = {
      labelGrid: new Original() as unknown,
      edgeAnchorGrid: new Original() as unknown,
      resetLabelGrid() {
        this.labelGrid = new Original()
        this.edgeAnchorGrid = new Original()
      },
    }
    installUnboundedLabelGrid({ labelRenderer: renderer })
    expect(renderer.labelGrid).toBeInstanceOf(UnboundedLabelGrid)
    renderer.resetLabelGrid()
    expect(renderer.labelGrid).toBeInstanceOf(UnboundedLabelGrid)
    expect(renderer.edgeAnchorGrid).toBeInstanceOf(Original)
  })

  it('falla en voz alta si sigma ya no tiene esa rejilla', () => {
    expect(() => installUnboundedLabelGrid({})).toThrow(/rejilla de etiquetas/)
  })
})

describe('UnboundedLabelGrid sin solapes', () => {
  const grid = (width: (k: string) => number) => {
    const g = new UnboundedLabelGrid(width)
    g.resizeAndClear({ width: 800, height: 600 }, 120)
    return g
  }

  it('dos etiquetas anchas a la misma altura en celdas vecinas: solo una, la que no tapa el icono de la otra', () => {
    const g = grid(() => 200)
    g.add('a', 12, { x: 10, y: 50 })
    g.add('b', 12, { x: 130, y: 52 })
    g.organize()
    // la de «a» se extendería sobre el icono de «b» (a 120 px): se queda la de «b», que no tapa a nadie
    expect(g.getLabelsToDisplay(1, 0.35, { x1: 0, y1: 0, x2: 800, y2: 600 })).toEqual(['b'])
  })

  it('una etiqueta que taparía el icono de otro nodo no sale, aunque ese nodo no tenga etiqueta', () => {
    const g = grid(() => 300)
    g.add('ancha', 20, { x: 0, y: 100 })
    g.add('vecino', 5, { x: 200, y: 100 })
    g.add('lejos', 5, { x: 0, y: 400 })
    g.organize()
    const shown = g.getLabelsToDisplay(1, 0.35, { x1: -50, y1: 0, x2: 800, y2: 600 })
    expect(shown).not.toContain('ancha')
    expect(shown).toContain('lejos')
  })

  it('los nodos con prioridad (resaltados) eligen primero, aunque su celda ya tenga etiqueta', () => {
    const g = new UnboundedLabelGrid(
      () => 80,
      () => new Set(['marcado']),
    )
    g.resizeAndClear({ width: 800, height: 600 }, 120)
    g.add('grande', 30, { x: 10, y: 50 })
    g.add('marcado', 5, { x: 40, y: 52 })
    g.organize()
    const shown = g.getLabelsToDisplay(1, 0.35, { x1: 0, y1: 0, x2: 800, y2: 600 })
    expect(shown).toContain('marcado')
  })

  it('las mismas a distinta altura o con zoom cercano no se pisan y salen las dos', () => {
    const g = grid(() => 200)
    g.add('a', 12, { x: 10, y: 50 })
    g.add('b', 12, { x: 130, y: 90 })
    g.organize()
    expect(g.getLabelsToDisplay(1, 0.35, { x1: 0, y1: 0, x2: 800, y2: 600 }).sort()).toEqual(['a', 'b'])
    const h = grid(() => 200)
    h.add('a', 12, { x: 10, y: 50 })
    h.add('b', 12, { x: 130, y: 52 })
    h.organize()
    // a zoom 0,25 hay 120 / 0,25 = 480 px de pantalla entre ellas: caben
    expect(h.getLabelsToDisplay(0.25, 0.35, { x1: 0, y1: 0, x2: 800, y2: 600 }).sort()).toEqual(['a', 'b'])
  })

  it('ignora nodos sin posición válida', () => {
    const g = grid(() => 50)
    g.add('nan', 12, { x: Number.NaN, y: 0 })
    g.organize()
    expect(g.getLabelsToDisplay(1, 0.35)).toEqual([])
  })
})

describe('UnboundedLabelGrid con resaltados', () => {
  it('lo resaltado lleva siempre etiqueta (un camino se lee entero) y tapa a lo normal', () => {
    const marked = new Set(['m1', 'm2'])
    const g = new UnboundedLabelGrid(
      () => 300,
      () => marked,
    )
    g.resizeAndClear({ width: 800, height: 600 }, 120)
    g.add('m1', 5, { x: 0, y: 100 })
    g.add('normal', 5, { x: 150, y: 100 })
    g.add('m3', 5, { x: 0, y: 300 })
    g.add('m2', 5, { x: 150, y: 300 })
    g.organize()
    marked.add('m3')
    const shown = g.getLabelsToDisplay(1, 0.35, { x1: -50, y1: 0, x2: 800, y2: 600 })
    expect(shown).toContain('m1')
    expect(shown).not.toContain('normal')
    expect(shown).toContain('m3')
    expect(shown).toContain('m2')
  })
})

describe('UnboundedLabelGrid de lejos (nivel de detalle, F3b-B6)', () => {
  const fill = (g: UnboundedLabelGrid, n: number) => {
    g.resizeAndClear({ width: 800, height: 600 }, 120)
    for (let i = 0; i < n; i++) g.add(`n${i}`, 5, { x: (i % 200) * 130, y: Math.floor(i / 200) * 130 })
    g.organize()
  }
  const all = { x1: -1e6, y1: -1e6, x2: 1e6, y2: 1e6 }

  it(`con más de ${LABELS_MAX_IN_VIEW} nodos a la vista no hay etiquetas, salvo las resaltadas`, () => {
    const marked = new Set(['n7'])
    const g = new UnboundedLabelGrid(
      () => 60,
      () => marked,
    )
    fill(g, LABELS_MAX_IN_VIEW + 1)
    expect(g.getLabelsToDisplay(1, 0.35, all)).toEqual(['n7'])
    const plain = new UnboundedLabelGrid(() => 60)
    fill(plain, LABELS_MAX_IN_VIEW + 1)
    expect(plain.getLabelsToDisplay(1, 0.35, all)).toEqual([])
  })

  it('con el tope justo sigue buscándoles sitio', () => {
    const g = new UnboundedLabelGrid(() => 60)
    fill(g, LABELS_MAX_IN_VIEW)
    expect(g.getLabelsToDisplay(1, 0.35, all).length).toBeGreaterThan(100)
  })
})
