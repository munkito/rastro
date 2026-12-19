import { expect } from 'vitest'
import {
  frame,
  type ImageScope,
  type ImageTheme,
  type RawEdge,
  type RawScene,
  type SceneNode,
} from '../scene'
import { sceneToSvg } from '../svg'

const VIEWPORT = { width: 800, height: 600 }

export function node(id: string, over: Partial<SceneNode> = {}): SceneNode {
  return { id, x: 100, y: 100, r: 10, color: '#336699', label: id, icon: '', opacity: 1, ...over }
}

export function edge(source: string, target: string, over: Partial<RawEdge> = {}): RawEdge {
  return { source, target, color: '#888888', width: 1, head: true, tail: false, ...over }
}

export interface Opts {
  scope?: ImageScope
  scale?: number
  theme?: ImageTheme
  labels?: boolean
}

export function render(raw: Partial<RawScene>, o: Opts = {}): string {
  const scene = frame(
    { nodes: [], edges: [], legend: [], ...raw },
    {
      scope: o.scope ?? 'graph',
      viewport: VIEWPORT,
      scale: o.scale ?? 2,
      theme: o.theme ?? 'light',
      labels: o.labels ?? true,
    },
  )
  return sceneToSvg(scene)
}

export function parse(svg: string): Document {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
  expect(doc.getElementsByTagName('parsererror').length, svg.slice(0, 300)).toBe(0)
  return doc
}

export const FORBIDDEN_TAGS = ['script', 'foreignObject', 'iframe', 'object', 'embed', 'link', 'style', 'animate', 'set']

export function assertNoExecutable(doc: Document) {
  for (const t of FORBIDDEN_TAGS) {
    expect(doc.getElementsByTagName(t).length, `<${t}>`).toBe(0)
  }
  for (const el of Array.from(doc.getElementsByTagName('*'))) {
    for (const a of Array.from(el.attributes)) {
      const name = a.name.toLowerCase()
      expect(name.startsWith('on'), `${el.tagName}@${a.name}`).toBe(false)
      if (name === 'href' || name.endsWith(':href') || name === 'src') {
        const v = a.value.trim().toLowerCase()
        expect(v.startsWith('javascript:'), a.value).toBe(false)
        expect(/^(https?:|\/\/|file:|ftp:)/.test(v), a.value).toBe(false)
        expect(v === '' || v.startsWith('#') || v.startsWith('data:image/svg+xml') || v.startsWith('data:image/png'), a.value).toBe(true)
      }
      expect(/url\(\s*['"]?\s*(javascript|https?|\/\/|file)/i.test(a.value), a.value).toBe(false)
      expect(/expression\(/i.test(a.value), a.value).toBe(false)
    }
  }
}

export function assertSane(svg: string) {
  const doc = parse(svg)
  assertNoExecutable(doc)
  expect(svg).not.toMatch(/NaN|Infinity/)
  expect(svg).not.toMatch(/<!ENTITY|<!DOCTYPE/i)
  return doc
}

export const NASTY: string[] = [
  '<script>alert(1)</script>',
  '"><script>alert(1)</script>',
  "' onload='alert(1)",
  '" onmouseover="alert(1)',
  ']]>',
  '<![CDATA[x]]>',
  '<!ENTITY xxe SYSTEM "file:///etc/passwd">',
  '<!DOCTYPE x [<!ENTITY a "b">]>&a;',
  '&lt;&amp;&#0;&#x0;&unknown;',
  '&#x1;',
  '\uD800',
  'a\uDC00b',
  '\uD83D',
  '￾￿',
  '\u0000',
  Array.from({ length: 32 }, (_, i) => String.fromCharCode(i)).join(''),
  '‮evil‬',
  '😀👨‍👩‍👧‍👦🇪🇸',
  '</text></svg><script>1</script>',
  '<foreignObject><body onload=alert(1)></foreignObject>',
  '<?xml version="1.0"?><?pi x?>',
  '<!-- comment -->',
  'x'.repeat(100000),
  '  \u0085',
  '',
]

