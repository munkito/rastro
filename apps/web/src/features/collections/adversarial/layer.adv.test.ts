import { describe, expect, it } from 'vitest'
import { newGraph } from '../../graph/mirror'
import { computeCollections, type Collection } from '../compute'
import { applyCollections, clearCollections, COLLECTION_PREFIX, COLLECTION_SIZE, isCollectionId } from '../layer'

const none = new Set<string>()
const opts = { threshold: 5, exclude: none, ungrouped: none }
const label = (c: Collection) => `${c.members.length} × ${c.type}`

/** hub -> l0..l(n-1), cada hoja en (i*10, 100); además un nodo ajeno `lone` con atributos propios. */
function build(n = 6) {
  const g = newGraph()
  g.addNode('hub', { x: 0, y: 0, color: '#111', label: 'hub' })
  g.addNode('lone', { x: 500, y: 500, color: '#222', label: 'lone' })
  for (let i = 0; i < n; i++) {
    g.addNode(`l${i}`, { x: i * 10, y: 100, color: '#3b82f6', label: `l${i}` })
    g.addEdgeWithKey(`e${i}`, 'hub', `l${i}`, { size: 2 })
  }
  g.addEdgeWithKey('eh', 'hub', 'lone', { size: 1 })
  return g
}
const cols = (g: ReturnType<typeof build>, o = opts): Collection[] =>
  computeCollections(
    {
      nodes: g.nodes().filter((id) => !isCollectionId(id)).map((id) => ({ id, type: id.startsWith('l') && id !== 'lone' ? 'T' : 'D' })),
      edges: g.edges().filter((e) => !e.startsWith('cole:')).map((e) => ({ source: g.source(e), target: g.target(e) })),
    },
    o,
  )
const snapshot = (g: ReturnType<typeof build>) =>
  JSON.stringify({ n: g.nodes().sort().map((id) => [id, g.getNodeAttributes(id)]), e: g.edges().sort().map((e) => [e, g.source(e), g.target(e), g.getEdgeAttributes(e)]) })

describe('F3b-05 capa de colecciones: constantes', () => {
  it('F3b-05: isCollectionId reconoce solo el prefijo «col:»', () => {
    expect(COLLECTION_PREFIX).toBe('col:')
    expect(isCollectionId('col:abc')).toBe(true)
    expect(isCollectionId('col:')).toBe(true)
    expect(isCollectionId('COL:abc')).toBe(false)
    expect(isCollectionId(' col:abc')).toBe(false)
    expect(isCollectionId('xcol:abc')).toBe(false)
    expect(isCollectionId('')).toBe(false)
  })
  it('F3b-05: el nodo de colección es mayor que un nodo normal', () => {
    expect(COLLECTION_SIZE).toBeGreaterThan(12)
  })
})

describe('F3b-05 capa de colecciones: applyCollections', () => {
  it('F3b-05: añade un nodo «col:» por colección con la etiqueta dada, y devuelve miembros y enlaces a ocultar', () => {
    const g = build()
    const [c] = cols(g)
    const r = applyCollections(g, [c!], label)
    expect(g.hasNode(c!.key)).toBe(true)
    expect(g.getNodeAttribute(c!.key, 'label')).toBe('6 × T')
    expect([...r.members].sort()).toEqual(c!.members)
    expect([...r.memberEdges].sort()).toEqual(['e0', 'e1', 'e2', 'e3', 'e4', 'e5'])
  })

  it('F3b-05: los miembros y sus enlaces siguen en el grafo (solo se ocultan fuera)', () => {
    const g = build()
    const [c] = cols(g)
    applyCollections(g, [c!], label)
    for (const m of c!.members) expect(g.hasNode(m)).toBe(true)
    for (let i = 0; i < 6; i++) expect(g.hasEdge(`e${i}`)).toBe(true)
  })

  it('F3b-05: el nodo de colección queda dentro de la caja de sus miembros (centro, o el miembro más cercano a él)', () => {
    const g = build()
    const [c] = cols(g)
    applyCollections(g, [c!], label)
    const x = g.getNodeAttribute(c!.key, 'x') as number
    expect(x).toBeGreaterThanOrEqual(0)
    expect(x).toBeLessThanOrEqual(50)
    expect(Math.abs(x - 25)).toBeLessThanOrEqual(10)
    expect(g.getNodeAttribute(c!.key, 'y')).toBeCloseTo(100, 5)
  })

  it('F3b-05: un enlace agregado por vecino, y ninguno extra', () => {
    const g = build()
    const [c] = cols(g)
    applyCollections(g, [c!], label)
    const touching = g.edges().filter((e) => g.source(e) === c!.key || g.target(e) === c!.key)
    expect(touching).toHaveLength(1)
    const e = touching[0]!
    expect([g.source(e), g.target(e)].sort()).toEqual([c!.key, 'hub'].sort())
  })

  it('F3b-05: no toca nodos ni enlaces que no son de colección', () => {
    const g = build()
    const before = JSON.stringify([g.getNodeAttributes('hub'), g.getNodeAttributes('lone'), g.getNodeAttributes('l0'), g.getEdgeAttributes('eh'), g.getEdgeAttributes('e0')])
    const [c] = cols(g)
    const r = applyCollections(g, [c!], label)
    expect(JSON.stringify([g.getNodeAttributes('hub'), g.getNodeAttributes('lone'), g.getNodeAttributes('l0'), g.getEdgeAttributes('eh'), g.getEdgeAttributes('e0')])).toBe(before)
    expect(r.members.has('hub')).toBe(false)
    expect(r.members.has('lone')).toBe(false)
    expect(r.memberEdges).not.toContain('eh')
  })

  it('F3b-05: idempotente: aplicar dos veces da el mismo grafo y el mismo resultado', () => {
    const g = build()
    const cs = cols(g)
    const r1 = applyCollections(g, cs, label)
    const s1 = snapshot(g)
    const r2 = applyCollections(g, cs, label)
    expect(snapshot(g)).toBe(s1)
    expect([...r2.members].sort()).toEqual([...r1.members].sort())
    expect([...r2.memberEdges].sort()).toEqual([...r1.memberEdges].sort())
  })

  it('F3b-05: aplicar con una lista distinta sustituye lo anterior (no acumula nodos viejos)', () => {
    const g = build()
    const cs = cols(g)
    applyCollections(g, cs, label)
    const r = applyCollections(g, [], label)
    expect(g.nodes().filter(isCollectionId)).toEqual([])
    expect(g.edges().filter((e) => e.startsWith('cole:'))).toEqual([])
    expect(r.members.size).toBe(0)
    expect(r.memberEdges).toEqual([])
  })

  it('F3b-05: lista vacía en un grafo sin colecciones no cambia nada', () => {
    const g = build()
    const s = snapshot(g)
    const r = applyCollections(g, [], label)
    expect(snapshot(g)).toBe(s)
    expect(r.members.size).toBe(0)
  })

  it('F3b-05: varias colecciones a la vez, cada una con su nodo', () => {
    const g = build(6)
    for (let i = 0; i < 6; i++) {
      g.addNode(`m${i}`, { x: 1000 + i, y: 0, color: '#abc', label: `m${i}` })
      g.addEdgeWithKey(`f${i}`, 'lone', `m${i}`, {})
    }
    const cs = computeCollections(
      { nodes: g.nodes().map((id) => ({ id, type: id[0] === 'l' && id !== 'lone' ? 'T' : id[0] === 'm' ? 'M' : 'D' })), edges: g.edges().map((e) => ({ source: g.source(e), target: g.target(e) })) },
      opts,
    )
    expect(cs).toHaveLength(2)
    const r = applyCollections(g, cs, label)
    expect(g.nodes().filter(isCollectionId)).toHaveLength(2)
    expect(r.members.size).toBe(12)
    expect(r.memberEdges).toHaveLength(12)
  })

  it('F3b-05: un miembro que ya no está en el grafo no revienta (colección obsoleta)', () => {
    const g = build()
    const [c] = cols(g)
    g.dropNode('l2')
    expect(() => applyCollections(g, [c!], label)).not.toThrow()
    expect(g.hasNode('l2')).toBe(false)
  })

  it('F3b-05: una etiqueta vacía o con HTML se guarda tal cual, sin evaluar', () => {
    const g = build()
    const [c] = cols(g)
    applyCollections(g, [c!], () => '<img src=x onerror=alert(1)>')
    expect(g.getNodeAttribute(c!.key, 'label')).toBe('<img src=x onerror=alert(1)>')
  })

  it('F3b-05: enlaces agregados con peso: el grosor crece con el número de enlaces pero no pasa de 5 px', () => {
    const g = newGraph()
    g.addNode('hub', { x: 0, y: 0 })
    for (let i = 0; i < 600; i++) {
      g.addNode(`l${i}`, { x: i, y: 0 })
      g.addEdgeWithKey(`e${i}`, 'hub', `l${i}`, {})
    }
    const cs = computeCollections(
      { nodes: g.nodes().map((id) => ({ id, type: id === 'hub' ? 'D' : 'T' })), edges: g.edges().map((e) => ({ source: g.source(e), target: g.target(e) })) },
      { threshold: 500, exclude: none, ungrouped: none },
    )
    applyCollections(g, cs, label)
    const agg = g.edges().filter((e) => g.source(e) === cs[0]!.key || g.target(e) === cs[0]!.key)
    expect(agg).toHaveLength(1)
    const size = g.getEdgeAttribute(agg[0]!, 'size') as number
    expect(size).toBeGreaterThanOrEqual(1)
    expect(size).toBeLessThanOrEqual(5)
  })

  it('F3b-05: la capa no llama a la colección con una clave sin prefijo (id siempre empieza por col:)', () => {
    const g = build()
    const cs = cols(g)
    applyCollections(g, cs, label)
    for (const c of cs) expect(isCollectionId(c.key)).toBe(true)
  })

  it('F3b-05: miembros con posición no finita no dejan el nodo de colección con NaN en un grafo que sigma pinta', () => {
    const g = build()
    const [c] = cols(g)
    g.setNodeAttribute('l0', 'x', Number.NaN)
    applyCollections(g, [c!], label)
    const x = g.getNodeAttribute(c!.key, 'x') as number
    const y = g.getNodeAttribute(c!.key, 'y') as number
    expect(Number.isFinite(x)).toBe(true)
    expect(Number.isFinite(y)).toBe(true)
  })
})

describe('F3b-05 capa de colecciones: clearCollections', () => {
  it('F3b-05: deja el grafo como estaba antes de aplicar', () => {
    const g = build()
    const s = snapshot(g)
    applyCollections(g, cols(g), label)
    clearCollections(g)
    expect(snapshot(g)).toBe(s)
  })

  it('F3b-05: es idempotente y no falla en un grafo sin colecciones', () => {
    const g = build()
    const s = snapshot(g)
    clearCollections(g)
    clearCollections(g)
    expect(snapshot(g)).toBe(s)
  })

  it('F3b-05: nunca borra un nodo normal cuyo id parezca de colección sin serlo (p. ej. «colega»)', () => {
    const g = build()
    g.addNode('colega', { x: 1, y: 1 })
    applyCollections(g, cols(g), label)
    clearCollections(g)
    expect(g.hasNode('colega')).toBe(true)
  })

  it('F3b-05: clear no borra enlaces originales aunque un nodo de colección los toque', () => {
    const g = build()
    applyCollections(g, cols(g), label)
    clearCollections(g)
    for (let i = 0; i < 6; i++) expect(g.hasEdge(`e${i}`)).toBe(true)
    expect(g.hasEdge('eh')).toBe(true)
  })
})
