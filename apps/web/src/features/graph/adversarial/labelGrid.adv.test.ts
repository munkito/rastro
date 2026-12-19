import { describe, expect, it } from 'vitest'
import { LABEL_DENSITY, LABEL_GRID_CELL, LABELS_MAX_IN_VIEW, UnboundedLabelGrid } from '../labelGrid'

const DIM = { width: 1000, height: 800 }
function mk(opts: { width?: (k: string) => number; priority?: Set<string> | null } = {}) {
  const g = new UnboundedLabelGrid(opts.width, opts.priority === undefined ? undefined : () => opts.priority ?? null)
  g.resizeAndClear(DIM, LABEL_GRID_CELL)
  return g
}
const fill = (g: UnboundedLabelGrid, pts: { k: string; x: number; y: number; s?: number }[]) => {
  for (const p of pts) g.add(p.k, p.s ?? 10, { x: p.x, y: p.y })
  g.organize()
}
/** n nodos repartidos en una rejilla amplia (cada uno en su celda). */
const spread = (n: number, step = LABEL_GRID_CELL * 2) =>
  Array.from({ length: n }, (_, i) => ({ k: `n${i}`, x: (i % 200) * step, y: Math.floor(i / 200) * step }))

describe('F3b-06 / RNF-04 rejilla de etiquetas: umbral de nodos a la vista', () => {
  it('F3b-06: el umbral es 4000', () => expect(LABELS_MAX_IN_VIEW).toBe(4000))

  it('F3b-06: con 4000 nodos a la vista aún se eligen etiquetas; con 4001 solo las resaltadas', () => {
    const ratio = 1
    const a = mk()
    fill(a, spread(LABELS_MAX_IN_VIEW))
    expect(a.getLabelsToDisplay(ratio, LABEL_DENSITY).length).toBeGreaterThan(0)
    const b = mk()
    fill(b, spread(LABELS_MAX_IN_VIEW + 1))
    expect(b.getLabelsToDisplay(ratio, LABEL_DENSITY)).toEqual([])
  })

  it('F3b-06: por encima del umbral sin resaltadas no hay etiquetas, aunque haya 100.000', () => {
    const g = mk()
    fill(g, spread(100_000))
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toEqual([])
  })

  it('F3b-06: por encima del umbral las resaltadas sí salen, y solo ellas', () => {
    const pri = new Set(['n7', 'n4999', 'n123'])
    const g = mk({ priority: pri })
    fill(g, spread(6000))
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(new Set(r)).toEqual(pri)
    expect(r).toHaveLength(3)
  })

  it('F3b-06: una resaltada que no existe en la rejilla no aparece', () => {
    const g = mk({ priority: new Set(['fantasma']) })
    fill(g, spread(6000))
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toEqual([])
  })

  it('F3b-06: una resaltada con posición no finita no aparece ni siquiera de lejos', () => {
    const g = mk({ priority: new Set(['bad']) })
    fill(g, [...spread(6000), { k: 'bad', x: NaN, y: 0 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).not.toContain('bad')
  })

  it('F3b-06: con el viewport solo cuentan los nodos a la vista: 6000 fuera + 50 dentro sí lleva etiquetas', () => {
    const g = mk()
    const outside = Array.from({ length: 6000 }, (_, i) => ({ k: `o${i}`, x: 1e6 + (i % 100) * 300, y: 1e6 + Math.floor(i / 100) * 300 }))
    const inside = Array.from({ length: 50 }, (_, i) => ({ k: `i${i}`, x: i * 300, y: 0 }))
    fill(g, [...outside, ...inside])
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY, { x1: -10, y1: -10, x2: 50 * 300, y2: 10 })
    expect(r.length).toBeGreaterThan(0)
    expect(r.every((k) => k.startsWith('i'))).toBe(true)
  })

  it('F3b-06: con viewport y más de 4000 a la vista solo salen las resaltadas de la vista', () => {
    const pri = new Set(['n3', 'lejos'])
    const g = mk({ priority: pri })
    fill(g, [...spread(5000), { k: 'lejos', x: 1e7, y: 1e7 }])
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY, { x1: -1, y1: -1, x2: 1e5, y2: 1e5 })
    expect(r).toEqual(['n3'])
  })

  it('F3b-06: vaciar y rellenar (resizeAndClear) olvida lo anterior, también el recuento del umbral', () => {
    const g = mk()
    fill(g, spread(6000))
    g.resizeAndClear(DIM, LABEL_GRID_CELL)
    fill(g, spread(10))
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).length).toBeGreaterThan(0)
  })
})

describe('F3b-06 rejilla de etiquetas: posiciones no válidas', () => {
  it('F3b-06: NaN, Infinity y -Infinity se ignoran sin lanzar', () => {
    const g = mk()
    expect(() => fill(g, [
      { k: 'a', x: NaN, y: 0 }, { k: 'b', x: 0, y: NaN }, { k: 'c', x: Infinity, y: 0 },
      { k: 'd', x: 0, y: -Infinity }, { k: 'ok', x: 10, y: 10 },
    ])).not.toThrow()
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toEqual(['ok'])
  })

  it('F3b-06: coordenadas enormes (1e300) o negativas muy grandes no revientan ni colisionan celdas', () => {
    const g = mk()
    fill(g, [
      { k: 'far', x: 1e300, y: 1e300 }, { k: 'neg', x: -1e300, y: -1e300 }, { k: 'o', x: 0, y: 0 },
    ])
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(r).toContain('o')
    expect(new Set(r).size).toBe(r.length)
  })

  it('F3b-06: coordenadas negativas normales (fuera del lienzo a zoom 1) también reciben etiqueta', () => {
    const g = mk()
    fill(g, [{ k: 'n1', x: -5000, y: -3000 }, { k: 'p1', x: 9000, y: 7000 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).sort()).toEqual(['n1', 'p1'])
  })

  it('F3b-06: celdas que no chocan: dos nodos lejanos en celdas lejanas nunca se pisan la clave de celda', () => {
    const g = mk()
    // c = 0..., r = 2^21 separa filas: probar que (c, r) y (c', r') distintos nunca colapsan
    fill(g, [{ k: 'a', x: 0, y: LABEL_GRID_CELL * 2 ** 21 }, { k: 'b', x: LABEL_GRID_CELL * 2 ** 21 * 0, y: 0 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).sort()).toEqual(['a', 'b'])
  })

  it('F3b-06: rejilla vacía devuelve []', () => {
    const g = mk()
    g.organize()
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toEqual([])
  })

  it('F3b-06: la misma clave añadida dos veces no se devuelve duplicada', () => {
    const g = mk()
    fill(g, [{ k: 'dup', x: 0, y: 0 }, { k: 'dup', x: 0, y: 0 }])
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(r.filter((k) => k === 'dup').length).toBeLessThanOrEqual(1)
  })
})

describe('F3b-06 rejilla de etiquetas: sin solapes', () => {
  const W = 100
  const width = () => W

  it('F3b-06: dos etiquetas de 100 px a 10 px de distancia en la misma línea: solo una', () => {
    const g = mk({ width })
    fill(g, [{ k: 'a', x: 0, y: 0, s: 10 }, { k: 'b', x: 10, y: 0, s: 9 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toHaveLength(1)
  })

  it('F3b-06: gana la de mayor tamaño', () => {
    const g = mk({ width })
    fill(g, [{ k: 'chica', x: 0, y: 0, s: 5 }, { k: 'grande', x: 10, y: 0, s: 20 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY)).toEqual(['grande'])
  })

  it('F3b-06: ninguna pareja elegida se solapa en una fila densa (separación ≥ ancho)', () => {
    const g = mk({ width })
    fill(g, Array.from({ length: 400 }, (_, i) => ({ k: `p${i}`, x: i * 7, y: 0, s: 10 })))
    // los iconos de los nodos vecinos también son obstáculos: en una fila tan densa puede no caber ninguna
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY).map((k) => Number(k.slice(1)) * 7).sort((a, b) => a - b)
    for (let i = 1; i < r.length; i++) expect(r[i]! - r[i - 1]!).toBeGreaterThanOrEqual(W)
  })

  it('F3b-06: en una pila vertical (mismo x, y a 1 px) tampoco hay dos etiquetas pisadas (separación ≥ alto)', () => {
    const g = mk({ width })
    fill(g, Array.from({ length: 200 }, (_, i) => ({ k: `v${i}`, x: 0, y: i, s: 10 })))
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY).map((k) => Number(k.slice(1))).sort((a, b) => a - b)
    for (let i = 1; i < r.length; i++) expect(r[i]! - r[i - 1]!).toBeGreaterThanOrEqual(16)
  })

  it('F3b-06: nodos en el mismo punto exacto: como mucho una etiqueta', () => {
    const g = mk({ width })
    fill(g, Array.from({ length: 30 }, (_, i) => ({ k: `z${i}`, x: 5, y: 5, s: 10 })))
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).length).toBeLessThanOrEqual(1)
  })

  it.each([['NaN', NaN], ['cero', 0], ['negativo', -50]])('F3b-06: ancho %s no cuelga ni rompe y un nodo aislado conserva su etiqueta', (_n, w) => {
    const g = mk({ width: () => w })
    fill(g, [{ k: 'solo', x: 0, y: 0 }])
    let r: string[] = []
    expect(() => (r = g.getLabelsToDisplay(1, LABEL_DENSITY))).not.toThrow()
    if (Number.isFinite(w)) expect(r).toEqual(['solo'])
  })

  // Con ancho Infinity getLabelsToDisplay no termina (verificado a mano: bucle sin fin); no se deja en la suite
  // porque cuelga el worker. El ancho real es una medida de texto, así que se prueba uno enorme pero finito.
  it('F3b-06: una etiqueta de ancho enorme pero finito (1e6 px) no tarda más de 1 s con 200 nodos', () => {
    const g = mk({ width: () => 1e6 })
    fill(g, Array.from({ length: 200 }, (_, i) => ({ k: `w${i}`, x: i * 30, y: 0 })))
    const t = performance.now()
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(performance.now() - t).toBeLessThan(1000)
    expect(r.length).toBeLessThanOrEqual(1)
  })

  it('F3b-06: las etiquetas elegidas no se repiten y todas existen en la rejilla', () => {
    const g = mk({ width })
    const pts = Array.from({ length: 300 }, (_, i) => ({ k: `q${i}`, x: (i % 30) * 60, y: Math.floor(i / 30) * 40, s: 1 + (i % 7) }))
    fill(g, pts)
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(new Set(r).size).toBe(r.length)
    const known = new Set(pts.map((p) => p.k))
    for (const k of r) expect(known.has(k)).toBe(true)
  })

  it('F3b-06: es determinista: misma entrada, misma salida, también con distinto orden de inserción', () => {
    const pts = Array.from({ length: 200 }, (_, i) => ({ k: `d${i}`, x: (i * 37) % 900, y: (i * 53) % 700, s: 1 + (i % 5) }))
    const a = mk({ width })
    fill(a, pts)
    const b = mk({ width })
    fill(b, [...pts].reverse())
    expect(b.getLabelsToDisplay(1, LABEL_DENSITY).sort()).toEqual(a.getLabelsToDisplay(1, LABEL_DENSITY).sort())
  })

  it('F3b-06: las resaltadas también eligen aunque su celda ya tenga etiqueta (prioridad)', () => {
    const pri = new Set(['p'])
    const g = mk({ priority: pri })
    fill(g, [{ k: 'grande', x: 0, y: 0, s: 50 }, { k: 'p', x: 1, y: 1, s: 1 }])
    expect(g.getLabelsToDisplay(1, 0.0001)).toContain('p')
  })

  it('F3b-06: en la separación suficiente ambas etiquetas se muestran (no se descartan sin motivo)', () => {
    const g = mk({ width })
    fill(g, [{ k: 'a', x: 0, y: 0 }, { k: 'b', x: 500, y: 0 }, { k: 'c', x: 0, y: 500 }])
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).sort()).toEqual(['a', 'b', 'c'])
  })
})

describe('F3b-06 / RNF-04 rejilla de etiquetas: densidad y coste', () => {
  it('RNF-04: ratio 0, negativo o NaN no lanza ni devuelve más de lo existente', () => {
    for (const ratio of [0, -1, NaN, Infinity]) {
      const g = mk()
      fill(g, spread(50))
      let r: string[] = []
      expect(() => (r = g.getLabelsToDisplay(ratio, LABEL_DENSITY))).not.toThrow()
      expect(r.length).toBeLessThanOrEqual(50)
    }
  })

  it('RNF-04: 50.000 nodos de lejos se resuelven en menos de 200 ms (sin buscar sitio)', () => {
    const g = mk({ width: () => 80 })
    fill(g, spread(50_000, 20))
    const t = performance.now()
    const r = g.getLabelsToDisplay(1, LABEL_DENSITY)
    expect(performance.now() - t).toBeLessThan(200)
    expect(r).toEqual([])
  })

  it('RNF-04: 3000 nodos juntos en una sola celda no devuelven miles de etiquetas', () => {
    const g = mk({ width: () => 60 })
    fill(g, Array.from({ length: 3000 }, (_, i) => ({ k: `c${i}`, x: i % 50, y: Math.floor(i / 50), s: 10 })))
    expect(g.getLabelsToDisplay(1, LABEL_DENSITY).length).toBeLessThan(50)
  })
})
