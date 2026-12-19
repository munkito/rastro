import { describe, expect, it } from 'vitest'
import { LEGEND_MAX_PX } from '../viewlets/legendSize'
import { fitRatio, labelClashes } from './labelFit'
import { computeLayout, type LayoutKind } from './layoutCompute'
import type { LayoutEdge, LayoutNode } from './layouts'

/**
 * El grafo de las capturas y de `e2e/labels.spec.ts` (26 entidades) en el lienzo real de 1440×900 con los paneles
 * abiertos (840×782), menos la franja que se reserva a la leyenda de «Ver por» y al aviso. Los id cambian en cada
 * caso nuevo (UUID) y con ellos el orden que ve ELK: se prueban varios, porque en el navegador fallaba uno de cada tres.
 */
function captureGraph(seed: number): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  const values: string[] = []
  const links: [string, string][] = []
  const add = (v: string) => (values.push(v), v)
  const root = add('example.com')
  links.push([add('Example Org'), root])
  ;['www', 'mail', 'api', 'vpn', 'cdn', 'dev'].forEach((s, i) => {
    const d = add(`${s}.example.com`)
    links.push([root, d])
    for (let k = 0; k < (i % 3) + 1; k++) links.push([d, add(`192.0.2.${i * 10 + k + 1}`)])
  })
  for (const u of ['admin', 'soporte', 'facturas']) links.push([root, add(`${u}@example.com`)])
  const other = add('example.org')
  links.push([other, add('198.51.100.7')], [other, add('info@example.org')], ['192.0.2.11', '198.51.100.7'])
  let s = seed
  const rnd = () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648
  const ids = values.map(() => Math.floor(rnd() * 1e9).toString(36))
  const nodes: LayoutNode[] = values.map((value, i) => ({ id: ids[i]!, value, x: (i * 97) % 900, y: (i * 61) % 600, type: 't', pinned: false }))
  nodes.sort((a, b) => (a.id < b.id ? -1 : 1))
  const edges: LayoutEdge[] = links.map(([a, b], i) => ({ id: `l${i}`, source: ids[values.indexOf(a)]!, target: ids[values.indexOf(b)]! }))
  return { nodes, edges }
}

const VIEW = { width: 840, height: 782 - LEGEND_MAX_PX - 24 }
const KINDS: LayoutKind[] = ['hierarchical', 'orthogonal', 'circular', 'organic', 'block']

describe('el grafo de la captura, con la leyenda abierta', () => {
  for (const kind of KINDS)
    it(`${kind}: todas las etiquetas se leen, sea cual sea el orden de los id`, async () => {
      for (let seed = 1; seed <= 8; seed++) {
        const { nodes, edges } = captureGraph(seed)
        const pos = await computeLayout({ kind, nodes, edges, view: VIEW })
        const pts = nodes.map((n) => ({ ...pos.get(n.id)!, label: n.value }))
        const r = fitRatio(pts, VIEW)
        expect(labelClashes(pts, r), `orden ${seed}`).toBe(0)
        expect(r, `orden ${seed}`).toBeLessThanOrEqual(3.5)
      }
    }, 60000)
})
