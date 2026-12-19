import { describe, expect, it } from 'vitest'
import { fitRatio, labelClashes, separateLabels } from './labelFit'
import { computeLayout, type LayoutKind } from './layoutCompute'
import type { LayoutEdge, LayoutNode } from './layouts'

const node = (id: string, value: string, type = 'rastro.Domain'): LayoutNode => ({ id, x: 0, y: 0, type, value, pinned: false })

/** Como el grafo de la captura: una organización, su dominio y una capa ancha de 15 hijos con nietos. */
function wideTree(): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  const nodes = [node('org', 'Example Org', 'rastro.Organization'), node('root', 'example.com')]
  const edges: LayoutEdge[] = [{ source: 'org', target: 'root' }]
  const kids = [
    'www.example.com',
    'info@example.org',
    'admin@example.com',
    'mail.example.com',
    'api.example.com',
    'example.org',
    'vpn.example.com',
    'dev.example.com',
    'cdn.example.com',
    'shop.example.com',
    'blog.example.com',
    'sales@example.com',
    'ns1.example.com',
    'ns2.example.com',
    'mx1.example.com',
  ]
  kids.forEach((k, i) => {
    nodes.push(node(`k${i}`, k))
    edges.push({ source: 'root', target: `k${i}` })
  })
  for (let i = 0; i < 9; i++) {
    nodes.push(node(`ip${i}`, `192.0.2.${10 + i * 7}`, 'rastro.IPv4Address'))
    edges.push({ source: `k${i % 15}`, target: `ip${i}` })
  }
  return { nodes, edges }
}

/** 50 entidades al azar (semilla fija), con valores de longitudes variadas. */
function random50(): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  let seed = 7
  const rnd = () => (seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31
  const nodes: LayoutNode[] = []
  for (let i = 0; i < 50; i++) {
    const v = `${'host'.repeat(1 + Math.floor(rnd() * 4))}-${i}.example.net`
    nodes.push({
      ...node(`n${i}`, v, i % 3 ? 'rastro.Domain' : 'rastro.IPv4Address'),
      x: rnd() * 500,
      y: rnd() * 500,
    })
  }
  const edges: LayoutEdge[] = []
  for (let i = 1; i < 50; i++) edges.push({ source: `n${Math.floor(rnd() * i)}`, target: `n${i}` })
  return { nodes, edges }
}

const KINDS: LayoutKind[] = ['hierarchical', 'orthogonal', 'organic', 'circular', 'block']
// la ventana de 1440×900 que pide el criterio y el lienzo real que queda en ella entre los paneles
const VIEWS = [
  { width: 1440, height: 900 },
  { width: 840, height: 760 },
]

// criterio: ≤ 50 entidades en un lienzo de 1440×900; y el grafo de la captura en el lienzo real de esa ventana.
// Límite conocido: 50 valores de ~25 caracteres no caben en 840×760 (y el jerárquico no se puede plegar sin
// romper sus capas); ahí se ven las que caben y el resto al acercar.
const CASES = [
  ['capa ancha', wideTree, VIEWS[0]!],
  ['capa ancha', wideTree, VIEWS[1]!],
  ['50 al azar', random50, VIEWS[0]!],
] as const

describe('todas las etiquetas se leen al encuadrar (≤ 50 entidades)', () => {
  for (const [name, make, view] of CASES)
    for (const kind of KINDS)
      it(`${name}, ${kind}, ${view.width}×${view.height}`, async () => {
        const { nodes, edges } = make()
        const pos = await computeLayout({ kind, nodes, edges, view })
        const pts = nodes.map((n) => ({ ...pos.get(n.id)!, label: n.value }))
        expect(pts.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y))).toBe(true)
        const r = fitRatio(pts, view)
        expect(labelClashes(pts, r)).toBe(0)
        // y no a costa de alejarse tanto que sigma deje de pintar etiquetas (icono de menos de 6 px: r > 4)
        expect(r).toBeLessThanOrEqual(name === 'capa ancha' ? 1.6 : 3.5)
      }, 30000)
})

describe('separateLabels', () => {
  it('no mueve los fijados y separa los que se pisan', () => {
    const ps = [
      { x: 0, y: 0, label: 'a-muy-largo.example.com', pinned: true },
      { x: 10, y: 0, label: 'b.example.com' },
      { x: 20, y: 5, label: 'c.example.com' },
    ]
    separateLabels(ps, { width: 800, height: 600 })
    expect(ps[0]).toMatchObject({ x: 0, y: 0 })
    expect(labelClashes(ps, fitRatio(ps, { width: 800, height: 600 }))).toBe(0)
  })

  it('cuenta los choques de etiqueta con icono y con etiqueta', () => {
    expect(
      labelClashes(
        [
          { x: 0, y: 0, label: 'abc' },
          { x: 300, y: 0, label: 'def' },
        ],
        1,
      ),
    ).toBe(0)
    expect(
      labelClashes(
        [
          { x: 0, y: 0, label: 'abcdefghijkl' },
          { x: 40, y: 0, label: 'x' },
        ],
        1,
      ),
    ).toBeGreaterThan(0)
  })
})

describe('labelClashes cuenta lo mismo que la rejilla de etiquetas del lienzo', () => {
  // la rejilla (graph/labelGrid.ts) deja 3 px de aire alrededor de cada etiqueta: 16 + 3 + 3 = 22 px entre filas
  it('dos etiquetas a 21 px en vertical chocan; a 23 px, no', () => {
    const at = (dy: number) => [
      { x: 0, y: 0, label: 'www.example.com' },
      { x: 0, y: -dy, label: 'dev.example.com' },
    ]
    expect(labelClashes(at(21), 1)).toBeGreaterThan(0)
    expect(labelClashes(at(23), 1)).toBe(0)
  })

  it('un icono agrandado por «Ver por» tapa la etiqueta de al lado', () => {
    const ps = [
      { x: 0, y: 0, label: 'a.example.com', scale: 2.5 },
      { x: 0, y: -26, label: 'b.example.com' },
    ]
    expect(labelClashes(ps, 1)).toBeGreaterThan(0)
    expect(labelClashes(ps.map((p) => ({ ...p, scale: 1 })), 1)).toBe(0)
  })

  it('separar con iconos agrandados deja cero choques', () => {
    const ps = Array.from({ length: 12 }, (_, i) => ({ x: 0, y: -i * 20, label: `host-${i}.example.com`, scale: i % 3 === 0 ? 2.5 : 0.6 }))
    separateLabels(ps, { width: 840, height: 520 })
    expect(labelClashes(ps, fitRatio(ps, { width: 840, height: 520 }))).toBe(0)
  })
})
