import { describe, expect, it } from 'vitest'
import { frame, type RawScene } from './scene'

const raw = (over: Partial<RawScene> = {}): RawScene => ({
  nodes: [
    { id: 'a', x: 100, y: 100, r: 10, color: '#3b82f6', label: 'a.com', icon: '', opacity: 1 },
    { id: 'b', x: 300, y: 200, r: 10, color: '#ef4444', label: 'b.com', icon: '', opacity: 1 },
  ],
  edges: [{ source: 'a', target: 'b', color: '#888888', width: 1, head: true, tail: false }],
  legend: [],
  ...over,
})
const opts = { scope: 'graph' as const, viewport: { width: 800, height: 600 }, scale: 1, theme: 'light' as const, labels: true }

describe('frame', () => {
  it('«grafo entero» encuadra todo con margen, empezando en el borde', () => {
    const s = frame(raw(), opts)
    const xs = s.nodes.map((n) => n.x - n.r)
    expect(Math.min(...xs)).toBeGreaterThan(0)
    expect(Math.min(...xs)).toBeLessThan(40)
    expect(s.width).toBeGreaterThan(200)
    expect(s.nodes.every((n) => n.x + n.r <= s.width && n.y + n.r <= s.height)).toBe(true)
  })

  it('a 2× todo se dobla, y no pasa de 8.000 px por lado', () => {
    const one = frame(raw(), opts)
    const two = frame(raw(), { ...opts, scale: 2 })
    expect(two.width).toBeCloseTo(one.width * 2, 0)
    expect(two.nodes[0]!.r).toBe(20)
    const far = raw({ nodes: [...raw().nodes, { id: 'c', x: 90_000, y: 100, r: 10, color: '#000', label: '', icon: '', opacity: 1 }] })
    const big = frame(far, { ...opts, scale: 2 })
    expect(Math.max(big.width, big.height)).toBeLessThanOrEqual(8000)
  })

  it('«lo que se ve» guarda el tamaño de la vista y deja fuera lo que no cae en ella', () => {
    const r = raw({ nodes: [...raw().nodes, { id: 'z', x: 5000, y: 5000, r: 10, color: '#000', label: 'fuera', icon: '', opacity: 1 }] })
    const s = frame(r, { ...opts, scope: 'view' })
    expect([s.width, s.height]).toEqual([800, 600])
    expect(s.nodes.map((n) => n.id)).toEqual(['a', 'b'])
    expect(s.nodes[0]).toMatchObject({ x: 100, y: 100 })
  })

  it('un enlace con un extremo que no sale tampoco sale', () => {
    const s = frame(raw({ edges: [{ source: 'a', target: 'nada', color: '#000', width: 1, head: false, tail: false }] }), opts)
    expect(s.edges).toEqual([])
  })

  it('la leyenda añade su sitio abajo y no tapa el grafo', () => {
    const plain = frame(raw(), opts)
    const withLegend = frame(raw({ legend: [{ color: '#3b82f6', label: 'Dominio' }] }), opts)
    expect(withLegend.height).toBeGreaterThan(plain.height)
    expect(withLegend.legendY).toBeGreaterThanOrEqual(Math.max(...withLegend.nodes.map((n) => n.y + n.r)))
  })

  it('sin entidades da una imagen pequeña y válida', () => {
    const s = frame(raw({ nodes: [], edges: [] }), opts)
    expect(s.width).toBeGreaterThan(0)
    expect(s.height).toBeGreaterThan(0)
  })

  it('etiquetas largas se cortan y, con muchas entidades, no hay etiquetas', () => {
    const long = raw({ nodes: [{ id: 'a', x: 0, y: 0, r: 5, color: '#000', label: 'x'.repeat(300), icon: '', opacity: 1 }], edges: [] })
    expect(frame(long, opts).nodes[0]!.label).toHaveLength(61)
    expect(frame(long, { ...opts, labels: false }).nodes[0]!.label).toBe('')
  })
})
