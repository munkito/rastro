import { describe, expect, it } from 'vitest'
import { computeCollections, type CollectionInput } from './compute'

/** `n` hojas del mismo tipo colgando de `hub`. */
function star(n: number, type = 'rastro.IPv4Address', hub = 'h'): CollectionInput {
  const nodes = [{ id: hub, type: 'rastro.Domain' }]
  const edges: CollectionInput['edges'] = []
  for (let i = 0; i < n; i++) {
    nodes.push({ id: `${hub}${i}`, type })
    edges.push({ source: hub, target: `${hub}${i}` })
  }
  return { nodes, edges }
}
const opts = { threshold: 25, exclude: new Set<string>(), ungrouped: new Set<string>() }

describe('computeCollections', () => {
  it('umbral exacto: 24 no agrupa, 25 sí', () => {
    expect(computeCollections(star(24), opts)).toEqual([])
    const [c] = computeCollections(star(25), opts)
    expect(c!.members).toHaveLength(25)
    expect(c!.type).toBe('rastro.IPv4Address')
    expect(c!.neighbors).toEqual([{ id: 'h', out: 0, in: 25 }])
  })

  it('solo agrupa a quienes tienen exactamente los mismos vecinos, en el mismo sentido, y del mismo tipo', () => {
    const g = star(25)
    g.edges.push({ source: 'h0', target: 'x' })
    g.nodes.push({ id: 'x', type: 'rastro.Domain' })
    // h1 apunta al revés: otro vecindario
    g.edges.splice(1, 1, { source: 'h1', target: 'h' })
    g.nodes.push({ id: 'z', type: 'rastro.URL' })
    g.edges.push({ source: 'h', target: 'z' })
    expect(computeCollections(g, opts)).toEqual([])
    expect(computeCollections(g, { ...opts, threshold: 23 })[0]!.members).toHaveLength(23)
  })

  it('las excluidas (fijadas, seleccionadas, ocultas) quedan fuera y pueden romper el grupo', () => {
    const g = star(26)
    expect(computeCollections(g, { ...opts, exclude: new Set(['h0']) })[0]!.members).not.toContain('h0')
    expect(computeCollections(g, { ...opts, exclude: new Set(['h0', 'h1']) })).toEqual([])
  })

  it('las aisladas no se agrupan; los enlaces repetidos y los bucles no cambian el vecindario', () => {
    const g: CollectionInput = { nodes: Array.from({ length: 30 }, (_, i) => ({ id: `n${i}`, type: 'rastro.Phrase' })), edges: [] }
    expect(computeCollections(g, opts)).toEqual([])
    const s = star(25)
    s.edges.push({ source: 'h', target: 'h3' }, { source: 'h4', target: 'h4' })
    expect(computeCollections(s, opts)[0]!.members).toHaveLength(25)
  })

  it('la clave es estable (no depende del orden) y desagrupar por clave lo impide', () => {
    const a = computeCollections(star(30), opts)[0]!
    const rev = star(30)
    rev.nodes.reverse()
    rev.edges.reverse()
    const b = computeCollections(rev, opts)[0]!
    expect(b.key).toBe(a.key)
    expect(b.members).toEqual(a.members)
    expect(computeCollections(star(30), { ...opts, ungrouped: new Set([a.key]) })).toEqual([])
  })

  it('una entidad nueva con los mismos vecinos entra; una que cambia de vecinos sale; la clave no cambia', () => {
    const g = star(30)
    const k = computeCollections(g, opts)[0]!.key
    g.nodes.push({ id: 'nueva', type: 'rastro.IPv4Address' })
    g.edges.push({ source: 'h', target: 'nueva' })
    g.edges.push({ source: 'h5', target: 'otro' })
    g.nodes.push({ id: 'otro', type: 'rastro.Domain' })
    const [c] = computeCollections(g, opts)
    expect(c!.key).toBe(k)
    expect(c!.members).toContain('nueva')
    expect(c!.members).not.toContain('h5')
  })

  it('cuenta los enlaces agregados por vecino y sentido', () => {
    const g = star(25)
    g.nodes.push({ id: 'k', type: 'rastro.Domain' })
    for (let i = 0; i < 25; i++) g.edges.push({ source: `h${i}`, target: 'k' })
    const [c] = computeCollections(g, opts)
    expect(c!.neighbors).toEqual([
      { id: 'h', out: 0, in: 25 },
      { id: 'k', out: 25, in: 0 },
    ])
  })

  it('50.000 hojas en 2.000 grupos, en poco tiempo', () => {
    const nodes: CollectionInput['nodes'] = []
    const edges: CollectionInput['edges'] = []
    for (let h = 0; h < 2000; h++) {
      nodes.push({ id: `h${h}`, type: 'rastro.Domain' })
      for (let i = 0; i < 25; i++) {
        nodes.push({ id: `l${h}_${i}`, type: 'rastro.IPv4Address' })
        edges.push({ source: `h${h}`, target: `l${h}_${i}` })
      }
    }
    const t = performance.now()
    expect(computeCollections({ nodes, edges }, opts)).toHaveLength(2000)
    expect(performance.now() - t).toBeLessThan(1500)
  })
})
