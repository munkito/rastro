import { describe, expect, it } from 'vitest'
import { computeLayout } from '../analysis/layoutCompute'
import { fitRatio, labelClashes, type View } from '../analysis/labelFit'
import { GraphEngine } from '../graph/sync/engine'
import { FakeServer } from '../graph/sync/fakeServer'
import { opDelete } from '../graph/sync/ops'
import { entity } from '../graph/sync/testkit'
import type { Link } from '../graph/sync/types'
import { createdIds, placeImported } from './placeImported'

/**
 * El CSV de ejemplo de las capturas de F4a: 8 subdominios con su IP y uno sin ella (su IP no era válida), sobre un
 * grafo con dos entidades. El servidor deja lo importado en rejilla, en orden de fila (GRID_STEP 140).
 */
const VIEW: View = { width: 1400, height: 760 }
const HOSTS = ['www', 'mail', 'vpn', 'api', 'portal', 'cdn', 'intranet', 'tienda']
const IPS = ['192.0.2.', '198.51.100.', '203.0.113.']

function example() {
  const old = [entity('acme', { value: 'acme.example' }), entity('org', { type_id: 'rastro.Organization', value: 'Acme Ejemplo S.A.', x: -250 })]
  const rows: [string, string][] = HOSTS.map((h, i) => [`${h}.acme.example`, `${IPS[i % 3]}${10 + i}`])
  const values = [...rows.flat(), 'intranet2.acme.example']
  const side = Math.ceil(Math.sqrt(values.length))
  const news = values.map((v, i) =>
    entity(`n${i}`, { value: v, type_id: v.includes('acme') ? 'rastro.Domain' : 'rastro.IPv4Address', x: 300 + (i % side) * 140, y: Math.floor(i / side) * 140 }),
  )
  const links: Link[] = rows.map((_, i) => ({
    id: `l${i}`, source_id: `n${2 * i}`, target_id: `n${2 * i + 1}`, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1,
  }))
  return { old, news, links }
}

async function engineWith() {
  const { old, news, links } = example()
  const server = new FakeServer()
  server.seed([...old, ...news], links)
  const engine = new GraphEngine(server, { sleep: async () => undefined })
  await engine.load()
  return { engine, server, news, links }
}

const run = (req: Parameters<typeof computeLayout>[0]) => computeLayout(req)

describe('placeImported: colocar lo importado', () => {
  it('saca de la inversa las entidades creadas (no las fusionadas)', () => {
    expect(createdIds([opDelete(['a', 'b'], ['l']), { type: 'restore', payload: { entities: [], links: [] } }])).toEqual(['a', 'b'])
  })

  it('el CSV de ejemplo: todas las etiquetas caben al encuadrar, sin solapes, y cada dominio junto a su IP', async () => {
    const { engine, news, links } = await engineWith()
    const moved = await placeImported(engine, news.map((n) => n.id), new Set(), run, VIEW)
    await engine.drain()
    expect(moved).toBeGreaterThan(0)
    const m = engine.model
    // lo que ya había no se mueve
    expect(m.entities.get('acme')).toMatchObject({ x: 0, y: 0 })
    expect(m.entities.get('org')).toMatchObject({ x: -250, y: 0 })
    const pts = [...m.entities.values()].map((e) => ({ x: e.x, y: e.y, label: e.value }))
    expect(labelClashes(pts, fitRatio(pts, VIEW))).toBe(0)
    // pegado a su IP: cada enlace es más corto que la distancia media entre entidades
    const d = (a: string, b: string) => Math.hypot(m.entities.get(a)!.x - m.entities.get(b)!.x, m.entities.get(a)!.y - m.entities.get(b)!.y)
    const ids = [...m.entities.keys()]
    let sum = 0
    let n = 0
    for (const a of ids)
      for (const b of ids)
        if (a < b) {
          sum += d(a, b)
          n++
        }
    for (const l of links) expect(d(l.source_id, l.target_id)).toBeLessThan((sum / n) * 0.6)
  })

  it('no entra en deshacer: la importación sigue siendo un solo paso', async () => {
    const { engine, news } = await engineWith()
    await placeImported(engine, news.map((n) => n.id), new Set(), run, VIEW)
    await engine.drain()
    expect(engine.undoDepth).toBe(0)
  })

  it('si el layout falla, no mueve nada', async () => {
    const { engine, news } = await engineWith()
    const before = news.map((n) => ({ ...engine.model.entities.get(n.id)! }))
    expect(await placeImported(engine, news.map((n) => n.id), new Set(), () => Promise.reject(new Error('failed')), VIEW)).toBe(0)
    expect(news.map((n) => engine.model.entities.get(n.id))).toEqual(before)
  })

  it('sin entidades nuevas (todo se fusionó) no hace nada', async () => {
    const { engine } = await engineWith()
    expect(await placeImported(engine, [], new Set(), run, VIEW)).toBe(0)
  })
})
