import { describe, expect, it } from 'vitest'
import { blockByType, centroid, changedPositions, circular, recenter, SPACING } from '../layouts'
import type { LayoutEdge, LayoutNode, Positions } from '../layouts'
import { ELK_MAX_NODES, FA2_MAX_ITERATIONS, FA2_STEP, LayoutError, computeLayout, layered, organic } from '../layoutCompute'
import { MOVES_PER_OP, moveBodies } from '../applyLayout'

const N = (id: string, over: Partial<LayoutNode> = {}): LayoutNode => ({ id, x: 0, y: 0, type: 'T', value: id, pinned: false, ...over })
const many = (n: number, f: (i: number) => Partial<LayoutNode> = () => ({})) => Array.from({ length: n }, (_, i) => N(`n${i}`, { x: i, y: i * 2, ...f(i) }))
const finite = (p: Positions) => [...p.values()].every((v) => Number.isFinite(v.x) && Number.isFinite(v.y))

describe('F3a-07 layouts puros', () => {
  it('F3a-07: entrada vacía no lanza y da resultado vacío', () => {
    expect(circular([]).size).toBe(0)
    expect(blockByType([]).size).toBe(0)
    expect(changedPositions([], new Map())).toEqual([])
    expect(recenter(new Map(), { x: 1, y: 1 }).size).toBe(0)
    expect(Number.isFinite(centroid([]).x)).toBe(true)
    expect(Number.isFinite(centroid([]).y)).toBe(true)
  })

  it('F3a-07: un solo nodo da posición finita', () => {
    for (const f of [circular, blockByType]) {
      const p = f([N('a', { x: 7, y: 9 })])
      expect(p.size <= 1).toBe(true)
      expect(finite(p)).toBe(true)
    }
  })

  it('F3a-07: circular y bloque no mueven los fijados', () => {
    const nodes = many(20, (i) => ({ pinned: i % 3 === 0, type: i % 2 ? 'A' : 'B' }))
    for (const f of [circular, blockByType]) {
      const p = f(nodes)
      for (const n of nodes.filter((x) => x.pinned)) {
        const q = p.get(n.id)
        if (q) expect(q, `${f.name} ${n.id}`).toEqual({ x: n.x, y: n.y })
      }
      const moved = changedPositions(nodes, p)
      expect(moved.some((m) => nodes.find((n) => n.id === m.id)!.pinned)).toBe(false)
    }
  })

  it('F3a-07: todos fijados no se mueve ninguno', () => {
    const nodes = many(10, () => ({ pinned: true }))
    expect(changedPositions(nodes, circular(nodes))).toEqual([])
    expect(changedPositions(nodes, blockByType(nodes))).toEqual([])
  })

  it('F3a-07: todos los nodos en el mismo punto no produce NaN y los separa', () => {
    const nodes = Array.from({ length: 30 }, (_, i) => N(`n${i}`, { x: 5, y: 5 }))
    for (const f of [circular, blockByType]) {
      const p = f(nodes)
      expect(finite(p)).toBe(true)
      const uniq = new Set([...p.values()].map((v) => `${v.x.toFixed(3)},${v.y.toFixed(3)}`))
      expect(uniq.size).toBe(p.size)
    }
  })

  it('F3a-07: circular: ningún par de nodos coincide (separación positiva)', () => {
    const p = circular(many(100))
    const pts = [...p.values()]
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) expect(Math.hypot(pts[i]!.x - pts[j]!.x, pts[i]!.y - pts[j]!.y)).toBeGreaterThan(1)
  })

  it('F3a-07: bloque por tipo agrupa: mismo tipo más cerca de los suyos que de otro tipo', () => {
    const nodes = many(40, (i) => ({ type: i % 2 ? 'A' : 'B' }))
    const p = blockByType(nodes)
    const A = nodes.filter((n) => n.type === 'A').map((n) => p.get(n.id)!)
    const B = nodes.filter((n) => n.type === 'B').map((n) => p.get(n.id)!)
    const cx = (a: { x: number }[]) => a.reduce((s, v) => s + v.x, 0) / a.length
    const cy = (a: { y: number }[]) => a.reduce((s, v) => s + v.y, 0) / a.length
    expect(Math.hypot(cx(A) - cx(B), cy(A) - cy(B))).toBeGreaterThan(SPACING / 2)
  })

  it('F3a-07: tipos con nombres raros (__proto__, vacío) no rompen el bloque', () => {
    const nodes = ['__proto__', '', 'constructor', 'toString', '__proto__'].map((t, i) => N(`n${i}`, { type: t }))
    const p = blockByType(nodes)
    expect(p.size).toBe(5)
    expect(finite(p)).toBe(true)
  })

  it('F3a-07: ids duplicados o de Object.prototype no lanzan', () => {
    const nodes = [N('__proto__'), N('constructor', { x: 3 }), N('constructor', { x: 4 })]
    expect(() => circular(nodes)).not.toThrow()
    expect(() => blockByType(nodes)).not.toThrow()
  })

  it('F3a-07: coordenadas de entrada enormes o NaN no contaminan las posiciones de salida', () => {
    const nodes = [N('a', { x: NaN, y: 1 }), N('b', { x: 1e308, y: -1e308 }), N('c', { x: Infinity, y: 0 }), N('d')]
    for (const f of [circular, blockByType]) expect(finite(f(nodes)), f.name).toBe(true)
  })

  it('F3a-07: recenter lleva el centroide al destino y conserva distancias', () => {
    const pos: Positions = new Map([['a', { x: 0, y: 0 }], ['b', { x: 10, y: 4 }], ['c', { x: -4, y: 8 }]])
    const r = recenter(pos, { x: 100, y: -50 })
    const c = centroid(r.values())
    expect(c.x).toBeCloseTo(100, 6)
    expect(c.y).toBeCloseTo(-50, 6)
    expect(r.get('b')!.x - r.get('a')!.x).toBeCloseTo(10, 6)
    expect(r.get('b')!.y - r.get('a')!.y).toBeCloseTo(4, 6)
  })

  it('F3a-07: recenter no muta la entrada', () => {
    const pos: Positions = new Map([['a', { x: 1, y: 1 }]])
    recenter(pos, { x: 9, y: 9 })
    expect(pos.get('a')).toEqual({ x: 1, y: 1 })
  })

  it('F3a-07: changedPositions omite los que no cambian y los ids ausentes del resultado', () => {
    const nodes = [N('a', { x: 1, y: 1 }), N('b', { x: 2, y: 2 }), N('c', { x: 3, y: 3 })]
    const pos: Positions = new Map([['a', { x: 1, y: 1 }], ['b', { x: 5, y: 2 }], ['zzz', { x: 0, y: 0 }]])
    expect(changedPositions(nodes, pos)).toEqual([{ id: 'b', x: 5, y: 2 }])
  })

  it('F3a-07: changedPositions nunca devuelve ids que no están en los nodos', () => {
    const nodes = [N('a')]
    const out = changedPositions(nodes, new Map([['x', { x: 9, y: 9 }]]))
    expect(out).toEqual([])
  })
})

describe('F3a-07 moveBodies', () => {
  it('F3a-07: ningún trozo pasa de MOVES_PER_OP y no se pierde ninguna posición', () => {
    const total = MOVES_PER_OP * 2 + 123
    const nodes = many(total)
    const pos: Positions = new Map(nodes.map((n) => [n.id, { x: n.x + 1, y: n.y + 1 }]))
    const bodies = moveBodies(nodes, pos)
    expect(bodies.length).toBe(3)
    let sum = 0
    const seen = new Set<string>()
    for (const b of bodies) {
      expect(b.type).toBe('move')
      const ps = (b as { payload: { positions: { id: string }[] } }).payload.positions
      expect(ps.length).toBeLessThanOrEqual(MOVES_PER_OP)
      expect(ps.length).toBeGreaterThan(0)
      sum += ps.length
      ps.forEach((p) => seen.add(p.id))
    }
    expect(sum).toBe(total)
    expect(seen.size).toBe(total)
  })

  it('F3a-07: exactamente MOVES_PER_OP da una op; MOVES_PER_OP+1 da dos', () => {
    const mk = (n: number) => {
      const nodes = many(n)
      return moveBodies(nodes, new Map(nodes.map((x) => [x.id, { x: x.x + 1, y: x.y }])))
    }
    expect(mk(MOVES_PER_OP)).toHaveLength(1)
    expect(mk(MOVES_PER_OP + 1)).toHaveLength(2)
  })

  it('F3a-07: sin cambios no genera operaciones', () => {
    const nodes = many(100)
    expect(moveBodies(nodes, new Map(nodes.map((n) => [n.id, { x: n.x, y: n.y }])))).toEqual([])
    expect(moveBodies([], new Map())).toEqual([])
    expect(moveBodies(nodes, new Map())).toEqual([])
  })

  it('F3a-07: los fijados nunca aparecen en las operaciones', () => {
    const nodes = many(10, (i) => ({ pinned: i < 5 }))
    const bodies = moveBodies(nodes, new Map(nodes.map((n) => [n.id, { x: 999, y: 999 }])))
    const ids = bodies.flatMap((b) => (b as { payload: { positions: { id: string }[] } }).payload.positions.map((p) => p.id))
    expect(ids.sort()).toEqual(nodes.filter((n) => !n.pinned).map((n) => n.id).sort())
  })
})

describe('F3a-07 layouts de cálculo', () => {
  const edgesOf = (nodes: LayoutNode[]): LayoutEdge[] => nodes.slice(1).map((n, i) => ({ source: nodes[i]!.id, target: n.id }))

  it('F3a-07: organic con grafo vacío y con un nodo', async () => {
    expect((await organic([], [])).size).toBe(0)
    const p = await organic([N('a')], [])
    expect(finite(p)).toBe(true)
  })

  it('F3a-07: organic: posiciones finitas con nodos coincidentes y aristas a nodos que no existen', async () => {
    const nodes = Array.from({ length: 20 }, (_, i) => N(`n${i}`, { x: 3, y: 3 }))
    const edges: LayoutEdge[] = [...edgesOf(nodes), { source: 'n0', target: 'ghost' }, { source: 'ghost', target: 'ghost2' }, { source: 'n1', target: 'n1' }]
    const p = await organic(nodes, edges)
    expect(finite(p)).toBe(true)
    expect(p.has('ghost')).toBe(false)
  })

  it('F3a-07: organic no mueve los fijados', async () => {
    const nodes = many(15, (i) => ({ pinned: i % 4 === 0 }))
    const p = await organic(nodes, edgesOf(nodes))
    for (const n of nodes.filter((x) => x.pinned)) {
      const q = p.get(n.id)
      if (q) expect(q).toEqual({ x: n.x, y: n.y })
    }
  })

  it('F3a-07: organic para al primer paso si onStep devuelve false', async () => {
    const nodes = many(30)
    const calls: number[] = []
    const p = await organic(nodes, edgesOf(nodes), (done) => {
      calls.push(done)
      return false
    })
    expect(calls).toHaveLength(1)
    expect(calls[0]).toBeLessThanOrEqual(FA2_STEP)
    expect(finite(p)).toBe(true)
    expect(p.size).toBeGreaterThan(0)
  })

  it('F3a-07: organic acepta onStep asíncrono y nunca supera FA2_MAX_ITERATIONS', async () => {
    const nodes = many(10)
    let last = 0
    const p = await organic(nodes, edgesOf(nodes), async (done) => {
      last = done
      return true
    })
    expect(last).toBeLessThanOrEqual(FA2_MAX_ITERATIONS)
    expect(finite(p)).toBe(true)
  })

  it('F3a-07: organic: si onStep lanza, la promesa se rechaza (no se queda colgada)', async () => {
    const nodes = many(10)
    await expect(organic(nodes, edgesOf(nodes), () => { throw new Error('boom') })).rejects.toThrow('boom')
  })

  it('F3a-07: layered con un nodo, sin aristas y con aristas a nodos fantasma', async () => {
    expect(finite(await layered([N('a')], [], 'DOWN', false))).toBe(true)
    const nodes = many(5)
    const p = await layered(nodes, [{ source: 'n0', target: 'ghost' }, { source: 'n0', target: 'n0' }, ...edgesOf(nodes)], 'RIGHT', true)
    expect(finite(p)).toBe(true)
  })

  it('F3a-07: layered: DOWN/UP y RIGHT/LEFT son opuestos y cada par se despliega en su eje', async () => {
    // El sentido visual de «abajo» depende del eje y de sigma (y hacia arriba), así que solo se exige coherencia.
    const nodes = [N('a'), N('b')]
    const e = [{ source: 'a', target: 'b' }]
    const dy = async (d: 'DOWN' | 'UP') => { const p = await layered(nodes, e, d, false); return { dy: p.get('b')!.y - p.get('a')!.y, dx: p.get('b')!.x - p.get('a')!.x } }
    const dx = async (d: 'RIGHT' | 'LEFT') => { const p = await layered(nodes, e, d, false); return { dy: p.get('b')!.y - p.get('a')!.y, dx: p.get('b')!.x - p.get('a')!.x } }
    const [D, U, R, L] = [await dy('DOWN'), await dy('UP'), await dx('RIGHT'), await dx('LEFT')]
    expect(Math.sign(D.dy)).toBe(-Math.sign(U.dy))
    expect(D.dy).not.toBe(0)
    expect(Math.abs(D.dx)).toBeLessThan(Math.abs(D.dy))
    expect(Math.sign(R.dx)).toBe(-Math.sign(L.dx))
    expect(R.dx).not.toBe(0)
    expect(Math.abs(R.dy)).toBeLessThan(Math.abs(R.dx))
  })

  it('F3a-07: layered no mueve los fijados (si los devuelve, en su sitio)', async () => {
    const nodes = [N('a', { x: 500, y: 500, pinned: true }), N('b'), N('c')]
    const p = await layered(nodes, [{ source: 'a', target: 'b' }, { source: 'b', target: 'c' }], 'DOWN', false)
    const q = p.get('a')
    if (q) expect(q).toEqual({ x: 500, y: 500 })
  })

  it('F3a-07: layered con ciclos no cuelga', async () => {
    const nodes = many(6)
    const e = [...edgesOf(nodes), { source: 'n5', target: 'n0' }, { source: 'n3', target: 'n1' }]
    expect(finite(await layered(nodes, e, 'DOWN', true))).toBe(true)
  })

  it('F3a-07: ELK por encima del límite se rechaza con LayoutError too_big', async () => {
    const nodes = many(ELK_MAX_NODES + 1)
    for (const kind of ['hierarchical', 'orthogonal'] as const) {
      const err = await computeLayout({ kind, nodes, edges: [], direction: 'DOWN' }).catch((e) => e)
      expect(err, kind).toBeInstanceOf(LayoutError)
      expect(String((err as LayoutError).message + (err as { code?: string }).code)).toMatch(/too_big/)
    }
  })

  it('F3a-07: circular y bloque no tienen el límite de ELK (5.001 nodos funcionan)', async () => {
    const nodes = many(ELK_MAX_NODES + 1)
    for (const kind of ['circular', 'block'] as const) {
      const p = await computeLayout({ kind, nodes, edges: [] })
      expect(p.size).toBeGreaterThan(0)
      expect(finite(p)).toBe(true)
    }
  })

  it('F3a-07: computeLayout con 0 nodos devuelve vacío para todos los tipos', async () => {
    for (const kind of ['organic', 'hierarchical', 'orthogonal', 'circular', 'block'] as const) {
      expect((await computeLayout({ kind, nodes: [], edges: [] })).size, kind).toBe(0)
    }
  })

  it('F3a-07: kind desconocido se rechaza, no devuelve basura', async () => {
    await expect(computeLayout({ kind: 'magia' as 'organic', nodes: many(3), edges: [] })).rejects.toBeDefined()
  })

  it('F3a-07: dirección omitida en jerárquico usa un valor por defecto válido', async () => {
    const p = await computeLayout({ kind: 'hierarchical', nodes: many(3), edges: edgesOf(many(3)) })
    expect(finite(p)).toBe(true)
  })

})
