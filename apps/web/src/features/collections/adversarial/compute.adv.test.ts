import { describe, expect, it } from 'vitest'
import { computeCollections, DEFAULT_THRESHOLD, type CollectionInput } from '../compute'

const none = new Set<string>()
const o = (threshold: number, exclude: Set<string> = none, ungrouped: Set<string> = none) => ({ threshold, exclude, ungrouped })

/** n hojas `${p}${i}` del tipo T colgando de un centro `hub` (tipo D). */
function star(n: number, p = 'l', type = 'T'): CollectionInput {
  const nodes = [{ id: 'hub', type: 'D' }]
  const edges: { source: string; target: string }[] = []
  for (let i = 0; i < n; i++) {
    nodes.push({ id: `${p}${i}`, type })
    edges.push({ source: 'hub', target: `${p}${i}` })
  }
  return { nodes, edges }
}

describe('F3b-05 colecciones: umbral', () => {
  it('F3b-05: el umbral por defecto es 25', () => expect(DEFAULT_THRESHOLD).toBe(25))

  it('F3b-05: 24 no agrupa y 25 sí con umbral 25', () => {
    expect(computeCollections(star(24), o(25))).toEqual([])
    const c = computeCollections(star(25), o(25))
    expect(c).toHaveLength(1)
    expect(c[0]!.members).toHaveLength(25)
  })

  it('F3b-05: umbrales extremos 5 y 500', () => {
    expect(computeCollections(star(4), o(5))).toEqual([])
    expect(computeCollections(star(5), o(5))).toHaveLength(1)
    expect(computeCollections(star(499), o(500))).toEqual([])
    expect(computeCollections(star(500), o(500))).toHaveLength(1)
  })

  it('F3b-05: un umbral fuera de rango (0, 1, negativo, NaN) no revienta (el rango 5-500 lo impone el store, no compute)', () => {
    for (const t of [0, 1, -3, Number.NaN]) expect(() => computeCollections(star(3), o(t))).not.toThrow()
  })

  it('F3b-05: umbral infinito no agrupa nada', () => {
    expect(computeCollections(star(100), o(Infinity))).toEqual([])
  })
})

describe('F3b-05 colecciones: vecinos exactos y sentido', () => {
  it('F3b-05: mismos vecinos en distinto sentido no son el mismo grupo', () => {
    const inp = star(30)
    // la mitad envía hacia hub en lugar de recibir
    inp.edges = inp.edges.map((e, i) => (i % 2 ? { source: e.target, target: e.source } : e))
    const c = computeCollections(inp, o(5))
    expect(c).toHaveLength(2)
    expect(c.map((x) => x.members.length).sort()).toEqual([15, 15])
    expect(c[0]!.key).not.toBe(c[1]!.key)
  })

  it('F3b-05: un solo vecino de más separa a la entidad del grupo', () => {
    const inp = star(30)
    inp.nodes.push({ id: 'x', type: 'D' })
    inp.edges.push({ source: 'x', target: 'l7' })
    const c = computeCollections(inp, o(25))
    expect(c).toHaveLength(1)
    expect(c[0]!.members).not.toContain('l7')
    expect(c[0]!.members).toHaveLength(29)
  })

  it('F3b-05: el mismo vecindario en tipos distintos no se mezcla', () => {
    const a = star(30, 'a', 'A')
    const b = star(30, 'b', 'B')
    const inp = { nodes: [...a.nodes, ...b.nodes.slice(1)], edges: [...a.edges, ...b.edges] }
    const c = computeCollections(inp, o(25))
    expect(c.map((x) => x.type).sort()).toEqual(['A', 'B'])
    for (const x of c) expect(x.members).toHaveLength(30)
  })

  it('F3b-05: nodos aislados nunca se agrupan, aunque haya miles', () => {
    const nodes = Array.from({ length: 1000 }, (_, i) => ({ id: `i${i}`, type: 'T' }))
    expect(computeCollections({ nodes, edges: [] }, o(5))).toEqual([])
  })

  it('F3b-05: un nodo con solo un bucle sigue siendo aislado (no se agrupa)', () => {
    const nodes = Array.from({ length: 40 }, (_, i) => ({ id: `i${i}`, type: 'T' }))
    const edges = nodes.map((n) => ({ source: n.id, target: n.id }))
    expect(computeCollections({ nodes, edges }, o(5))).toEqual([])
  })

  it('F3b-05: los bucles no cambian la firma', () => {
    const inp = star(30)
    const base = computeCollections(inp, o(25))
    const withLoops = { nodes: inp.nodes, edges: [...inp.edges, ...inp.nodes.slice(1, 10).map((n) => ({ source: n.id, target: n.id }))] }
    const c = computeCollections(withLoops, o(25))
    expect(c).toHaveLength(1)
    expect(c[0]!.key).toBe(base[0]!.key)
    expect(c[0]!.members).toEqual(base[0]!.members)
  })

  it('F3b-05: los enlaces duplicados no cambian la firma ni agrupan distinto', () => {
    const inp = star(30)
    const base = computeCollections(inp, o(25))
    const dup = { nodes: inp.nodes, edges: [...inp.edges, ...inp.edges.slice(0, 12), ...inp.edges.slice(0, 3)] }
    const c = computeCollections(dup, o(25))
    expect(c).toHaveLength(1)
    expect(c[0]!.key).toBe(base[0]!.key)
    expect(c[0]!.members).toHaveLength(30)
  })

  it('F3b-05: enlaces a entidades inexistentes no revientan ni crean vecinos fantasma', () => {
    const inp = star(30)
    inp.edges.push({ source: 'l0', target: 'fantasma' }, { source: 'nadie', target: 'l1' }, { source: 'nadie', target: 'fantasma' })
    let c: ReturnType<typeof computeCollections> = []
    expect(() => (c = computeCollections(inp, o(25)))).not.toThrow()
    expect(c).toHaveLength(1)
    expect(c[0]!.members).toHaveLength(30)
    expect(c[0]!.neighbors.map((n) => n.id)).not.toContain('fantasma')
  })

  it('F3b-05: ids con separadores y caracteres raros no provocan colisiones de firma', () => {
    // vecinos "a\nb" frente a vecinos "a" y "b": firmas distintas
    const nodes = [{ id: 'a', type: 'N' }, { id: 'b', type: 'N' }, { id: 'a\nb', type: 'N' }, { id: 'o:a', type: 'N' }]
    const A: typeof nodes = []
    const edges: { source: string; target: string }[] = []
    for (let i = 0; i < 10; i++) {
      A.push({ id: `p${i}`, type: 'T' }, { id: `q${i}`, type: 'T' })
      edges.push({ source: `p${i}`, target: 'a' }, { source: `p${i}`, target: 'b' }, { source: `q${i}`, target: 'a\nb' })
    }
    const c = computeCollections({ nodes: [...nodes, ...A], edges }, o(5))
    expect(c).toHaveLength(2)
    expect(c.map((x) => x.members.length)).toEqual([10, 10])
    expect(new Set(c.map((x) => x.key)).size).toBe(2)
  })

  it('F3b-05: una entidad con edge a sí misma y a otro vecino se agrupa por el otro vecino', () => {
    const inp = star(30)
    inp.edges.push({ source: 'l3', target: 'l3' })
    expect(computeCollections(inp, o(25))[0]!.members).toHaveLength(30)
  })
})

describe('F3b-05 colecciones: exclude y ungrouped', () => {
  it('F3b-05: las excluidas nunca están en una colección', () => {
    const ex = new Set(['l0', 'l1', 'l2'])
    const c = computeCollections(star(30), o(25, ex))
    expect(c).toHaveLength(1)
    for (const id of ex) expect(c[0]!.members).not.toContain(id)
    expect(c[0]!.members).toHaveLength(27)
  })

  it('F3b-05: excluir hasta bajar de umbral deshace el grupo (26 con 2 excluidas no, 25 sí)', () => {
    expect(computeCollections(star(27), o(25, new Set(['l0', 'l1'])))).toHaveLength(1)
    expect(computeCollections(star(27), o(25, new Set(['l0', 'l1', 'l2'])))).toEqual([])
  })

  it('F3b-05: excluir ids que no existen no afecta', () => {
    expect(computeCollections(star(25), o(25, new Set(['zzz', '', '__proto__'])))).toHaveLength(1)
  })

  it('F3b-05: excluir el vecino (hub) no impide agrupar a los miembros', () => {
    // el hub está oculto/fijado, pero las hojas siguen compartiendo vecino
    expect(computeCollections(star(25), o(25, new Set(['hub'])))).toHaveLength(1)
  })

  it('F3b-05: una colección desagrupada por su clave no se vuelve a formar', () => {
    const key = computeCollections(star(30), o(25))[0]!.key
    expect(computeCollections(star(30), o(25, none, new Set([key])))).toEqual([])
  })

  it('F3b-05: desagrupar una clave no afecta a otras colecciones', () => {
    const a = star(30, 'a', 'A')
    const b = star(30, 'b', 'B')
    const inp = { nodes: [...a.nodes, ...b.nodes.slice(1)], edges: [...a.edges, ...b.edges] }
    const all = computeCollections(inp, o(25))
    const ka = all.find((x) => x.type === 'A')!.key
    const rest = computeCollections(inp, o(25, none, new Set([ka])))
    expect(rest.map((x) => x.type)).toEqual(['B'])
  })

  it('F3b-05: una clave desagrupada inventada no hace nada', () => {
    expect(computeCollections(star(30), o(25, none, new Set(['col:00000000', 'e:l1', 'x'])))).toHaveLength(1)
  })
})

describe('F3b-05 colecciones: claves estables', () => {
  it('F3b-05: la clave empieza por «col:» y es corta', () => {
    const k = computeCollections(star(30), o(25))[0]!.key
    expect(k).toMatch(/^col:[0-9a-f]+$/)
    expect(k.length).toBeLessThanOrEqual(20)
  })

  it('F3b-05: la clave no depende del orden de nodos ni de enlaces', () => {
    const inp = star(30)
    const rev = { nodes: [...inp.nodes].reverse(), edges: [...inp.edges].reverse() }
    const a = computeCollections(inp, o(25))
    const b = computeCollections(rev, o(25))
    expect(b[0]!.key).toBe(a[0]!.key)
    expect(b[0]!.members).toEqual(a[0]!.members)
  })

  it('F3b-05: la clave no depende de quiénes son los miembros (ni de cuántos)', () => {
    const k25 = computeCollections(star(25), o(25))[0]!.key
    const k40 = computeCollections(star(40, 'z'), o(25))[0]!.key
    expect(k40).toBe(k25)
  })

  it('F3b-05: la clave cambia con el tipo y con el vecindario', () => {
    const base = computeCollections(star(25), o(25))[0]!.key
    expect(computeCollections(star(25, 'l', 'OTRO'), o(25))[0]!.key).not.toBe(base)
    const inp = star(25)
    inp.nodes.push({ id: 'v2', type: 'D' })
    for (let i = 0; i < 25; i++) inp.edges.push({ source: 'hub', target: `l${i}` }, { source: 'v2', target: `l${i}` })
    expect(computeCollections(inp, o(25))[0]!.key).not.toBe(base)
  })

  it('F3b-05: la clave cambia con el sentido', () => {
    const inp = star(25)
    const inv = { nodes: inp.nodes, edges: inp.edges.map((e) => ({ source: e.target, target: e.source })) }
    expect(computeCollections(inv, o(25))[0]!.key).not.toBe(computeCollections(inp, o(25))[0]!.key)
  })

  it('F3b-05: las claves de colecciones distintas son distintas', () => {
    const nodes: CollectionInput['nodes'] = []
    const edges: CollectionInput['edges'] = []
    for (let h = 0; h < 50; h++) {
      nodes.push({ id: `h${h}`, type: 'D' })
      for (let i = 0; i < 6; i++) {
        nodes.push({ id: `h${h}_${i}`, type: 'T' })
        edges.push({ source: `h${h}`, target: `h${h}_${i}` })
      }
    }
    const c = computeCollections({ nodes, edges }, o(5))
    expect(c).toHaveLength(50)
    expect(new Set(c.map((x) => x.key)).size).toBe(50)
  })
})

describe('F3b-05 colecciones: forma del resultado', () => {
  it('F3b-05: los miembros salen ordenados por id y sin repetidos', () => {
    const inp = star(30)
    inp.nodes = [inp.nodes[0]!, ...inp.nodes.slice(1).reverse(), ...inp.nodes.slice(1, 5)]
    const m = computeCollections(inp, o(25))[0]!.members
    expect(m).toEqual([...new Set(m)].sort())
  })

  it('F3b-05: un id de nodo repetido no cuenta dos veces para el umbral', () => {
    const inp = star(24)
    inp.nodes.push({ id: 'l0', type: 'T' }, { id: 'l1', type: 'T' })
    expect(computeCollections(inp, o(25))).toEqual([])
  })

  it('F3b-05: los vecinos agregados cuentan enlaces out e in por vecino', () => {
    const inp = star(25)
    inp.nodes.push({ id: 'k', type: 'D' })
    for (let i = 0; i < 25; i++) inp.edges.push({ source: `l${i}`, target: 'k' })
    for (let i = 0; i < 25; i++) inp.edges.push({ source: 'k', target: `l${i}` })
    const c = computeCollections(inp, o(25))[0]!
    const hub = c.neighbors.find((n) => n.id === 'hub')!
    const k = c.neighbors.find((n) => n.id === 'k')!
    // hub llega a los miembros: para el conjunto es «in» (llegan de él); k va y viene
    expect(hub.in + hub.out).toBe(25)
    expect(hub.in === 25 || hub.out === 25).toBe(true)
    expect(k.in).toBe(25)
    expect(k.out).toBe(25)
    expect(c.neighbors).toHaveLength(2)
  })

  it('F3b-05: un enlace duplicado no suma doble en los vecinos agregados', () => {
    const inp = star(25)
    inp.edges.push(...inp.edges.slice(0, 25))
    const hub = computeCollections(inp, o(25))[0]!.neighbors.find((n) => n.id === 'hub')!
    expect(hub.in + hub.out).toBe(25)
  })

  it('F3b-05: no muta la entrada ni los conjuntos', () => {
    const inp = star(30)
    const snap = JSON.stringify(inp)
    const ex = new Set(['l0'])
    computeCollections(inp, o(25, ex))
    expect(JSON.stringify(inp)).toBe(snap)
    expect([...ex]).toEqual(['l0'])
  })

  it('F3b-05: entrada vacía devuelve []', () => {
    expect(computeCollections({ nodes: [], edges: [] }, o(5))).toEqual([])
    expect(computeCollections({ nodes: [{ id: 'a', type: 'T' }], edges: [] }, o(5))).toEqual([])
  })

  it('F3b-05: ids que son nombres de Object.prototype no rompen (__proto__, constructor)', () => {
    const inp = star(30)
    inp.nodes.push({ id: '__proto__', type: 'T' }, { id: 'constructor', type: 'constructor' })
    inp.edges.push({ source: 'hub', target: '__proto__' }, { source: 'hub', target: 'constructor' })
    let c: ReturnType<typeof computeCollections> = []
    expect(() => (c = computeCollections(inp, o(25)))).not.toThrow()
    expect(c[0]!.members).toContain('__proto__')
  })

  it('F3b-05: 20.000 entidades en varios grupos se calculan en tiempo razonable', () => {
    const nodes: CollectionInput['nodes'] = []
    const edges: CollectionInput['edges'] = []
    for (let h = 0; h < 200; h++) {
      nodes.push({ id: `h${h}`, type: 'D' })
      for (let i = 0; i < 100; i++) {
        nodes.push({ id: `h${h}_${i}`, type: 'T' })
        edges.push({ source: `h${h}`, target: `h${h}_${i}` })
      }
    }
    const t = performance.now()
    const c = computeCollections({ nodes, edges }, o(25))
    expect(performance.now() - t).toBeLessThan(2000)
    expect(c).toHaveLength(200)
  })
})
