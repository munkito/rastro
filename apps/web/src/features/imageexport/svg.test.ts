import { describe, expect, it } from 'vitest'
import { IMAGE_THEMES, frame, type RawScene } from './scene'
import { sceneToSvg } from './svg'

const node = (id: string, label: string, extra = {}) => ({ id, x: 10, y: 10, r: 8, color: '#3b82f6', label, icon: '', opacity: 1, ...extra })
const build = (r: Partial<RawScene>, theme: 'light' | 'dark' = 'light') =>
  frame({ nodes: [], edges: [], legend: [], ...r }, { scope: 'graph', viewport: { width: 800, height: 600 }, scale: 1, theme, labels: true })
const parse = (svg: string) => new DOMParser().parseFromString(svg, 'image/svg+xml')
const ok = (svg: string) => {
  const doc = parse(svg)
  expect(doc.getElementsByTagName('parsererror')).toHaveLength(0)
  return doc
}

describe('sceneToSvg', () => {
  it('es un SVG válido con nodos, etiquetas y flechas', () => {
    const svg = sceneToSvg(
      build({
        nodes: [node('a', 'a.com'), { ...node('b', 'b.com'), x: 200, y: 120 }],
        edges: [{ source: 'a', target: 'b', color: '#888888', width: 2, head: true, tail: true }],
      }),
    )
    const doc = ok(svg)
    expect(doc.documentElement.getAttribute('xmlns')).toBe('http://www.w3.org/2000/svg')
    expect(doc.getElementsByTagName('circle').length).toBeGreaterThanOrEqual(2)
    expect(doc.getElementsByTagName('line')).toHaveLength(1)
    expect(doc.querySelectorAll('[data-arrow]')).toHaveLength(2)
    expect([...doc.getElementsByTagName('text')].map((t) => t.textContent)).toEqual(['a.com', 'b.com'])
  })

  it('las etiquetas van encima de los enlaces, sobre un fondo del color del lienzo', () => {
    const svg = sceneToSvg(
      build({
        nodes: [node('a', 'Acme Ejemplo S.A.'), { ...node('b', 'b.com'), x: 300, y: 10 }],
        edges: [{ source: 'a', target: 'b', color: '#888888', width: 1, head: true, tail: false }],
      }, 'dark'),
    )
    const doc = ok(svg)
    const groups = [...doc.documentElement.children].map((g) => [...g.attributes].map((a) => a.name).find((n) => n.startsWith('data-')))
    expect(groups.indexOf('data-labels')).toBeGreaterThan(groups.indexOf('data-edges'))
    const labels = doc.querySelector('[data-labels]')!
    expect(labels.getAttribute('stroke')).toBe(IMAGE_THEMES.dark.halo)
    const plates = labels.querySelectorAll('rect[data-label-bg]')
    expect(plates).toHaveLength(2)
    const text = labels.querySelectorAll('text')[0]!
    const plate = plates[0]!
    expect(plate.getAttribute('fill')).toBe(IMAGE_THEMES.dark.background)
    expect(plate.compareDocumentPosition(text) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const x = Number(text.getAttribute('x'))
    expect(Number(plate.getAttribute('x'))).toBeLessThan(x)
    expect(Number(plate.getAttribute('x')) + Number(plate.getAttribute('width'))).toBeGreaterThan(x + 'Acme Ejemplo S.A.'.length * 6)
  })

  it('escapa lo que trae el valor y no deja pasar etiquetas', () => {
    const evil = '<script>alert(1)</script> & "x" \'y\' ]]>'
    const svg = sceneToSvg(build({ nodes: [node('a', evil)] }))
    const doc = ok(svg)
    expect(doc.getElementsByTagName('script')).toHaveLength(0)
    expect(doc.getElementsByTagName('text')[0]!.textContent).toBe(evil)
    expect(svg).not.toContain('<script')
  })

  it('quita los caracteres de control que romperían el XML', () => {
    const doc = ok(sceneToSvg(build({ nodes: [node('a', 'a\u0000b\u0007c￾d\uD800e')] })))
    expect(doc.getElementsByTagName('text')[0]!.textContent).toBe('abcde')
  })

  it('un color o un icono raros no se cuelan como atributo', () => {
    const svg = sceneToSvg(
      build({
        nodes: [
          node('a', 'a', { color: 'red" onload="alert(1)', icon: 'javascript:alert(1)' }),
          node('b', 'b', { icon: 'https://evil.example/x.svg' }),
          node('c', 'c', { icon: 'data:image/svg+xml;charset=utf-8,%3Csvg%20a%3D%22%22%3E' }),
        ],
      }),
    )
    const doc = ok(svg)
    expect(svg).not.toContain('onload')
    expect(svg).not.toContain('javascript:')
    expect(svg).not.toContain('evil.example')
    const imgs = doc.getElementsByTagName('image')
    expect(imgs).toHaveLength(1)
    expect(imgs[0]!.getAttribute('href')).toMatch(/^data:image\/svg\+xml/)
  })

  it('con leyenda salen sus entradas; sin ella, no', () => {
    const legend = [
      { color: '#3b82f6', label: 'Dominio' },
      { color: '#ef4444', label: 'Vulnerabilidad <CVE>' },
    ]
    const doc = ok(sceneToSvg(build({ nodes: [node('a', 'a')], legend })))
    const texts = [...doc.getElementsByTagName('text')].map((t) => t.textContent)
    expect(texts).toEqual(expect.arrayContaining(['Dominio', 'Vulnerabilidad <CVE>']))
    expect(ok(sceneToSvg(build({ nodes: [node('a', 'a')] }))).querySelector('[data-legend]')).toBeNull()
  })

  it('el fondo sigue el tema elegido', () => {
    const light = ok(sceneToSvg(build({}, 'light'))).querySelector('[data-background]')!
    const dark = ok(sceneToSvg(build({}, 'dark'))).querySelector('[data-background]')!
    expect(light.getAttribute('fill')).not.toBe(dark.getAttribute('fill'))
  })

  it('un aro de marcador sale con su color y una entidad provisional, con su opacidad', () => {
    const doc = ok(sceneToSvg(build({ nodes: [node('a', 'a', { ring: '#d29922', opacity: 0.45 })] })))
    expect(doc.querySelector('[data-ring]')!.getAttribute('stroke')).toBe('#d29922')
    expect(doc.querySelector('[data-node]')!.getAttribute('opacity')).toBe('0.45')
  })
})
