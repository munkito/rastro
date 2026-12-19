import { describe, expect, it } from 'vitest'
import {
  frame,
  LEGEND_MAX_ITEMS,
  MAX_LABEL,
  MAX_SIDE,
  type LegendItem,
  type RawScene,
} from '../scene'
import { sceneToSvg } from '../svg'
import { assertSane, edge, NASTY, node, parse, render } from './helpers'

const VIEWPORT = { width: 800, height: 600 }

describe('svg adversarial: hostile text values', () => {
  it.each(NASTY.map((s, i) => [i, s] as const))('label #%i parses and is inert', (_i, s) => {
    const svg = render({ nodes: [node('a', { label: s }), node('b', { label: 'ok', x: 300 })], edges: [edge('a', 'b')] })
    assertSane(svg)
  })

  it.each(NASTY.map((s, i) => [i, s] as const))('legend label #%i parses and is inert', (_i, s) => {
    const svg = render({ nodes: [node('a')], legend: [{ color: '#fff', label: s }] })
    assertSane(svg)
  })

  it.each(NASTY.map((s, i) => [i, s] as const))('node id #%i does not leak into markup', (_i, s) => {
    const svg = render({ nodes: [node(s), node('b', { x: 200 })], edges: [edge(s, 'b')] })
    assertSane(svg)
  })

  it.each(NASTY.map((s, i) => [i, s] as const))('color/ring/edge color #%i is neutralised', (_i, s) => {
    const svg = render({
      nodes: [node('a', { color: s, ring: s }), node('b', { x: 200, color: s })],
      edges: [edge('a', 'b', { color: s })],
      legend: [{ color: s, label: 'l' }],
    })
    assertSane(svg)
  })

  it.each(NASTY.map((s, i) => [i, s] as const))('icon #%i is neutralised', (_i, s) => {
    const svg = render({ nodes: [node('a', { icon: s })] })
    assertSane(svg)
  })

  it('the literal payload text never appears as an element', () => {
    const svg = render({ nodes: [node('a', { label: '<script>alert(1)</script>' })] })
    const doc = parse(svg)
    expect(doc.getElementsByTagName('script').length).toBe(0)
    expect(svg).not.toContain('<script>')
  })

  it('markup in a label is kept as text, not as elements', () => {
    const svg = render({ nodes: [node('a', { label: '<b>x</b>&amp;' })] })
    const doc = parse(svg)
    expect(doc.getElementsByTagName('b').length).toBe(0)
    const texts = Array.from(doc.getElementsByTagName('text')).map((t) => t.textContent ?? '')
    expect(texts.some((t) => t.includes('<b>x</b>&amp;'))).toBe(true)
  })
})

describe('svg adversarial: labels', () => {
  const texts = (svg: string) => Array.from(parse(svg).getElementsByTagName('text')).map((t) => t.textContent ?? '')

  it('truncates long labels to MAX_LABEL plus an ellipsis', () => {
    const svg = render({ nodes: [node('a', { label: 'z'.repeat(5000) })] })
    const t = texts(svg).filter((x) => x.includes('z'))
    expect(t.length).toBeGreaterThan(0)
    for (const x of t) {
      expect(x.length).toBeLessThanOrEqual(MAX_LABEL + 3)
      expect(x.length).toBeGreaterThan(MAX_LABEL - 1)
      expect(/…|\.\.\./.test(x)).toBe(true)
    }
  })

  it('does not truncate a label of exactly MAX_LABEL', () => {
    const l = 'q'.repeat(MAX_LABEL)
    const svg = render({ nodes: [node('a', { label: l })] })
    expect(texts(svg).some((x) => x === l)).toBe(true)
  })

  it('does not split a surrogate pair when cutting', () => {
    const l = '😀'.repeat(MAX_LABEL * 2)
    const svg = render({ nodes: [node('a', { label: l })] })
    assertSane(svg)
    for (const x of texts(svg)) {
      expect(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(x)).toBe(false)
    }
  })

  it('emits no node labels when labels:false', () => {
    const svg = render({ nodes: [node('a', { label: 'SECRETLABEL' })] }, { labels: false })
    assertSane(svg)
    expect(svg).not.toContain('SECRETLABEL')
  })

  it('labels:false still shows legend labels', () => {
    const svg = render({ nodes: [node('a', { label: 'SECRETLABEL' })], legend: [{ color: '#f00', label: 'Persona' }] }, { labels: false })
    expect(svg).toContain('Persona')
    expect(svg).not.toContain('SECRETLABEL')
  })

  it('drops labels beyond LABEL_MAX_NODES nodes or at least stays valid and bounded', () => {
    const nodes = Array.from({ length: 2500 }, (_, i) => node('n' + i, { x: i % 50 * 20, y: Math.floor(i / 50) * 20, label: 'L' + i }))
    const svg = render({ nodes })
    assertSane(svg)
    expect(svg.length).toBeLessThan(5_000_000)
  })

  it('labels:true and theme dark both stay inert', () => {
    assertSane(render({ nodes: [node('a', { label: '<x/>' })] }, { theme: 'dark' }))
  })
})

describe('svg adversarial: numbers', () => {
  const BAD = [NaN, Infinity, -Infinity, -1, 0, 1e308, -1e308, 1e15, Number.MAX_VALUE, Number.MIN_VALUE, -0]

  it.each(BAD.map((n) => [n]))('coordinate %s yields finite output', (n) => {
    const svg = render({ nodes: [node('a', { x: n, y: n }), node('b', { x: 50, y: 50 })], edges: [edge('a', 'b')] })
    const doc = assertSane(svg)
    expect(doc.documentElement.tagName.toLowerCase()).toBe('svg')
  })

  it.each(BAD.map((n) => [n]))('radius %s yields finite output', (n) => {
    const svg = render({ nodes: [node('a', { r: n }), node('b', { x: 50, y: 50 })], edges: [edge('a', 'b')] })
    assertSane(svg)
  })

  it.each(BAD.map((n) => [n]))('opacity %s yields finite output', (n) => {
    assertSane(render({ nodes: [node('a', { opacity: n })] }))
  })

  it.each(BAD.map((n) => [n]))('edge width %s yields finite output', (n) => {
    assertSane(render({ nodes: [node('a'), node('b', { x: 50 })], edges: [edge('a', 'b', { width: n })] }))
  })

  it.each(BAD.map((n) => [n]))('scale %s yields finite output', (n) => {
    const scene = frame({ nodes: [node('a'), node('b', { x: 500, y: 400 })], edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: n, theme: 'light', labels: true })
    assertSane(sceneToSvg(scene))
    expect(Number.isFinite(scene.width)).toBe(true)
    expect(Number.isFinite(scene.height)).toBe(true)
    expect(scene.width).toBeLessThanOrEqual(MAX_SIDE)
    expect(scene.height).toBeLessThanOrEqual(MAX_SIDE)
  })

  it.each([
    [{ width: 0, height: 0 }],
    [{ width: NaN, height: NaN }],
    [{ width: -5, height: 600 }],
    [{ width: 1e9, height: 1e9 }],
  ])('viewport %j stays finite and bounded', (vp) => {
    for (const scope of ['graph', 'view'] as const) {
      const scene = frame({ nodes: [node('a')], edges: [], legend: [] }, { scope, viewport: vp, scale: 2, theme: 'light', labels: true })
      assertSane(sceneToSvg(scene))
      expect(scene.width).toBeLessThanOrEqual(MAX_SIDE)
      expect(scene.height).toBeLessThanOrEqual(MAX_SIDE)
      expect(scene.width).toBeGreaterThan(0)
      expect(scene.height).toBeGreaterThan(0)
    }
  })

  it('50k nodes spread over a huge area never exceed MAX_SIDE at scale 2', () => {
    const nodes = Array.from({ length: 50000 }, (_, i) => node('n' + i, { x: (i * 7919) % 200000 - 50000, y: (i * 104729) % 300000 - 90000 }))
    const scene = frame({ nodes, edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.width).toBeLessThanOrEqual(MAX_SIDE)
    expect(scene.height).toBeLessThanOrEqual(MAX_SIDE)
    const doc = parse(sceneToSvg(scene))
    const w = parseFloat(doc.documentElement.getAttribute('width') ?? '0')
    const h = parseFloat(doc.documentElement.getAttribute('height') ?? '0')
    expect(w).toBeLessThanOrEqual(MAX_SIDE)
    expect(h).toBeLessThanOrEqual(MAX_SIDE)
    // encuadre y SVG tardan ~0,5 s; el resto es el DOMParser de jsdom con un SVG de 50.000 nodos (~2 s en solitario,
    // más de 5 s con la suite en paralelo): el tope es de la prueba, no del código
  }, 20_000)

  it('a huge scale on a small graph is clamped', () => {
    const scene = frame({ nodes: [node('a'), node('b', { x: 4000, y: 4000 })], edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 50, theme: 'light', labels: true })
    expect(scene.width).toBeLessThanOrEqual(MAX_SIDE)
    expect(scene.height).toBeLessThanOrEqual(MAX_SIDE)
  })

  it('a long legend cannot push the height over MAX_SIDE', () => {
    const legend = Array.from({ length: 5000 }, (_, i) => ({ color: '#fff', label: 'T' + i }))
    const scene = frame({ nodes: [node('a'), node('b', { x: 700, y: 7000 })], edges: [], legend }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.height).toBeLessThanOrEqual(MAX_SIDE)
    assertSane(sceneToSvg(scene))
  })
})

describe('svg adversarial: structure', () => {
  it('an empty scene is a valid SVG with positive size', () => {
    const scene = frame({ nodes: [], edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    const doc = assertSane(sceneToSvg(scene))
    expect(doc.documentElement.tagName.toLowerCase()).toBe('svg')
    expect(scene.width).toBeGreaterThan(0)
    expect(scene.height).toBeGreaterThan(0)
  })

  it('an empty scene in view scope keeps the viewport size', () => {
    const scene = frame({ nodes: [], edges: [], legend: [] }, { scope: 'view', viewport: VIEWPORT, scale: 1, theme: 'dark', labels: true })
    assertSane(sceneToSvg(scene))
    expect(scene.width).toBe(VIEWPORT.width)
    expect(scene.height).toBe(VIEWPORT.height)
  })

  it('edges referencing missing nodes are dropped without throwing', () => {
    const raw = { nodes: [node('a')], edges: [edge('a', 'ghost'), edge('ghost', 'a'), edge('x', 'y')] }
    const scene = frame({ ...raw, legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    assertSane(sceneToSvg(scene))
    expect(scene.edges.length).toBe(0)
  })

  it('self-loops do not produce NaN', () => {
    const svg = render({ nodes: [node('a')], edges: [edge('a', 'a'), edge('a', 'a', { head: false, tail: true })] })
    assertSane(svg)
  })

  it('coincident nodes with an edge do not produce NaN (zero-length vector)', () => {
    assertSane(render({ nodes: [node('a'), node('b')], edges: [edge('a', 'b', { head: true, tail: true })] }))
  })

  it('duplicate node ids still give a valid SVG with no duplicate xml ids', () => {
    const svg = render({ nodes: [node('a', { icon: 'data:image/svg+xml;base64,PHN2Zy8+' }), node('a', { x: 300, icon: 'data:image/svg+xml;base64,PHN2Zy8+' })], edges: [edge('a', 'a')] })
    const doc = assertSane(svg)
    const ids = Array.from(doc.querySelectorAll('[id]')).map((e) => e.getAttribute('id'))
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('all element ids are unique in a normal graph', () => {
    const nodes = Array.from({ length: 30 }, (_, i) => node('n' + i, { x: i * 30, icon: 'data:image/svg+xml;base64,PHN2Zy8+' }))
    const doc = assertSane(render({ nodes }))
    const ids = Array.from(doc.querySelectorAll('[id]')).map((e) => e.getAttribute('id'))
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('view scope drops nodes outside the viewport and their labels', () => {
    const raw = { nodes: [node('in', { x: 100, y: 100, label: 'INSIDE' }), node('out', { x: 9000, y: 9000, label: 'OUTSIDE' }), node('neg', { x: -9000, y: -9000, label: 'NEGATIVE' })] }
    const scene = frame({ ...raw, edges: [], legend: [] }, { scope: 'view', viewport: VIEWPORT, scale: 1, theme: 'light', labels: true })
    const svg = sceneToSvg(scene)
    assertSane(svg)
    expect(svg).toContain('INSIDE')
    expect(svg).not.toContain('OUTSIDE')
    expect(svg).not.toContain('NEGATIVE')
  })

  it('view scope keeps the viewport proportions', () => {
    const scene = frame({ nodes: [node('a')], edges: [], legend: [] }, { scope: 'view', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.width / scene.height).toBeCloseTo(VIEWPORT.width / VIEWPORT.height, 1)
  })

  it('graph scope contains every node inside the canvas with margin', () => {
    const nodes = [node('a', { x: -500, y: -500 }), node('b', { x: 2000, y: 1500 })]
    const scene = frame({ nodes, edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 1, theme: 'light', labels: true })
    for (const n of scene.nodes) {
      expect(n.x - n.r).toBeGreaterThanOrEqual(0)
      expect(n.y - n.r).toBeGreaterThanOrEqual(0)
      expect(n.x + n.r).toBeLessThanOrEqual(scene.width)
      expect(n.y + n.r).toBeLessThanOrEqual(scene.height)
    }
  })

  it('does not mutate the input scene', () => {
    const raw: RawScene = { nodes: [node('a', { x: 1000, y: 1000 })], edges: [], legend: [{ color: '#fff', label: 'x' }] }
    const copy = JSON.parse(JSON.stringify(raw))
    frame(raw, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(raw).toEqual(copy)
  })

  it('dark and light themes give different backgrounds', () => {
    const l = render({ nodes: [node('a')] }, { theme: 'light' })
    const d = render({ nodes: [node('a')] }, { theme: 'dark' })
    expect(l).not.toBe(d)
  })
})

describe('svg adversarial: legend', () => {
  const many = (n: number): LegendItem[] => Array.from({ length: n }, (_, i) => ({ color: '#abcdef', label: 'Tipo' + i + 'X' }))

  it('shows at most LEGEND_MAX_ITEMS and a +N summary', () => {
    const scene = frame({ nodes: [node('a')], edges: [], legend: many(LEGEND_MAX_ITEMS + 13) }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.legend.length).toBe(LEGEND_MAX_ITEMS)
    expect(scene.legendMore).toBe(13)
    const svg = sceneToSvg(scene)
    assertSane(svg)
    expect(svg).toContain('+13')
    expect(svg).toContain('Tipo0X')
    expect(svg).not.toContain('Tipo' + LEGEND_MAX_ITEMS + 'X')
  })

  it('exactly LEGEND_MAX_ITEMS shows no +N', () => {
    const scene = frame({ nodes: [node('a')], edges: [], legend: many(LEGEND_MAX_ITEMS) }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.legendMore).toBe(0)
    expect(scene.legend.length).toBe(LEGEND_MAX_ITEMS)
    expect(sceneToSvg(scene)).not.toMatch(/\+\d/)
  })

  it('empty legend draws no legend entries', () => {
    const scene = frame({ nodes: [node('a')], edges: [], legend: [] }, { scope: 'graph', viewport: VIEWPORT, scale: 2, theme: 'light', labels: true })
    expect(scene.legend.length).toBe(0)
    expect(scene.legendMore).toBe(0)
  })

  it('legend far beyond the cap (100k) stays small', () => {
    const svg = render({ nodes: [node('a')], legend: many(100000) })
    assertSane(svg)
    expect(svg.length).toBeLessThan(200000)
  })

  it('legend long labels are truncated', () => {
    const svg = render({ nodes: [node('a')], legend: [{ color: '#fff', label: 'w'.repeat(9999) }] })
    const longest = Math.max(...Array.from(parse(svg).getElementsByTagName('text')).map((t) => (t.textContent ?? '').length))
    expect(longest).toBeLessThanOrEqual(MAX_LABEL + 3)
  })
})

