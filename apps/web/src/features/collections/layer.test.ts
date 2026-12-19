import { describe, expect, it } from 'vitest'
import { newGraph } from '../graph/mirror'
import { computeCollections } from './compute'
import { applyCollections, clearCollections, COLLECTION_SIZE, isCollectionId } from './layer'

function build(n: number) {
  const g = newGraph()
  g.addNode('h', { x: 0, y: 0, color: '#111', image: 'd.svg', label: 'h' })
  for (let i = 0; i < n; i++) {
    g.addNode(`h${i}`, { x: i * 10, y: 100, color: '#3b82f6', image: 'ip.svg', label: `h${i}` })
    g.addEdgeWithKey(`e${i}`, 'h', `h${i}`, {})
  }
  return g
}
const input = (g: ReturnType<typeof build>) => ({
  nodes: g
    .nodes()
    .filter((id) => !isCollectionId(id))
    .map((id) => ({ id, type: id === 'h' ? 'D' : 'IP' })),
  edges: g
    .edges()
    .filter((e) => !e.startsWith('cole:'))
    .map((e) => ({ source: g.source(e), target: g.target(e) })),
})
const opts = { threshold: 25, exclude: new Set<string>(), ungrouped: new Set<string>() }

describe('applyCollections', () => {
  it('añade el nodo en el miembro más cercano al centro (no encima del nodo del que cuelgan), con contador, y un enlace agregado; oculta miembros y enlaces', () => {
    const g = build(30)
    const cols = computeCollections(input(g), opts)
    const r = applyCollections(g, cols, (c) => `${c.members.length} × IP`)
    const k = cols[0]!.key
    expect(g.getNodeAttributes(k)).toMatchObject({
      x: 140,
      y: 100,
      size: COLLECTION_SIZE,
      label: '30 × IP',
      image: 'ip.svg',
      collection: true,
    })
    expect(g.edges('h', k)).toHaveLength(1)
    expect(g.getEdgeAttribute(g.edges('h', k)[0]!, 'label')).toBe('30')
    expect(r.members.size).toBe(30)
    expect(r.memberEdges).toHaveLength(30)
  })

  it('en una estrella (miembros en corro alrededor del centro) no se pone encima del centro', () => {
    const g = newGraph()
    g.addNode('h', { x: 0, y: 0, label: 'h' })
    for (let i = 0; i < 30; i++) {
      const t = (i / 30) * 2 * Math.PI
      g.addNode(`m${i}`, { x: 100 * Math.cos(t), y: 100 * Math.sin(t), label: '' })
      g.addEdgeWithKey(`e${i}`, 'h', `m${i}`, {})
    }
    const cols = computeCollections(input(g), opts)
    applyCollections(g, cols, () => '')
    const a = g.getNodeAttributes(cols[0]!.key)
    expect(Math.hypot(a.x as number, a.y as number)).toBeCloseTo(100)
  })

  it('volver a aplicar no duplica y aplicar nada lo quita todo', () => {
    const g = build(30)
    const cols = computeCollections(input(g), opts)
    applyCollections(g, cols, () => 'x')
    applyCollections(g, cols, () => 'x')
    expect(g.nodes().filter(isCollectionId)).toHaveLength(1)
    expect(applyCollections(g, [], () => 'x').members.size).toBe(0)
    expect(g.nodes().filter(isCollectionId)).toHaveLength(0)
    applyCollections(g, cols, () => 'x')
    clearCollections(g)
    expect(g.order).toBe(31)
  })

  it('dos colecciones enlazadas entre sí se unen con un solo enlace agregado', () => {
    const g = newGraph()
    for (let i = 0; i < 25; i++) {
      g.addNode(`a${i}`, { x: 0, y: i, label: '' })
      g.addNode(`b${i}`, { x: 100, y: i, label: '' })
    }
    for (let i = 0; i < 25; i++) for (let j = 0; j < 25; j++) g.addEdgeWithKey(`e${i}_${j}`, `a${i}`, `b${j}`, {})
    const inp = {
      nodes: g.nodes().map((id) => ({ id, type: id[0]! })),
      edges: g.edges().map((e) => ({ source: g.source(e), target: g.target(e) })),
    }
    const cols = computeCollections(inp, opts)
    expect(cols).toHaveLength(2)
    applyCollections(g, cols, () => '')
    const agg = g.edges().filter((e) => e.startsWith('cole:'))
    expect(agg).toHaveLength(1)
  })
})
