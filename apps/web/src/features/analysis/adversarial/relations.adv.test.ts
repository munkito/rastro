import { describe, expect, it } from 'vitest'
import { buildIndex, children, invert, neighbors, parents, sameType, shortestPath } from '../relations'
import type { RelLink } from '../relations'

let n = 0
const L = (s: string, t: string, direction = 'forward'): RelLink => ({ id: `l${++n}`, source_id: s, target_id: t, direction })
const arr = (x: Iterable<string>) => [...x].sort()

describe('F3a-01 relaciones: padres, hijos y vecinos', () => {
  it('F3a-01: forward y reverse invierten padre e hijo', () => {
    const idx = buildIndex([L('a', 'b', 'forward'), L('c', 'd', 'reverse')])
    expect(arr(children(idx, ['a']))).toEqual(['b'])
    expect(arr(parents(idx, ['b']))).toEqual(['a'])
    // reverse: el destino es el padre
    expect(arr(children(idx, ['d']))).toEqual(['c'])
    expect(arr(parents(idx, ['c']))).toEqual(['d'])
    expect(arr(children(idx, ['c']))).toEqual([])
  })

  it('F3a-01: both y none valen en los dos sentidos para padres e hijos', () => {
    for (const dir of ['both', 'none']) {
      const idx = buildIndex([L('a', 'b', dir)])
      expect(arr(children(idx, ['a']))).toContain('b')
      expect(arr(children(idx, ['b']))).toContain('a')
      expect(arr(parents(idx, ['a']))).toContain('b')
      expect(arr(parents(idx, ['b']))).toContain('a')
    }
  })

  it('F3a-01: dirección desconocida o vacía no rompe y no inventa entidades', () => {
    for (const dir of ['', 'sideways', '__proto__', 'FORWARD', 'constructor']) {
      const idx = buildIndex([L('a', 'b', dir)])
      const all = new Set([...children(idx, ['a']), ...parents(idx, ['a']), ...neighbors(idx, ['a'], 3)])
      for (const id of all) expect(['a', 'b']).toContain(id)
      // un enlace existe: como vecino siempre se ve (neighbors ignora la dirección)
      expect(neighbors(idx, ['a'], 1).has('b')).toBe(true)
    }
  })

  it('F3a-01: autobucle no rompe y no explota los saltos', () => {
    const idx = buildIndex([L('a', 'a'), L('a', 'b')])
    expect(arr(neighbors(idx, ['a'], 10))).toContain('b')
    expect(() => children(idx, ['a'])).not.toThrow()
    expect(() => parents(idx, ['a'])).not.toThrow()
  })

  it('F3a-01: enlaces paralelos y duplicados no repiten entidades', () => {
    const idx = buildIndex([L('a', 'b'), L('a', 'b'), L('a', 'b', 'reverse'), L('b', 'a', 'both')])
    for (const r of [children(idx, ['a']), parents(idx, ['a']), neighbors(idx, ['a'], 2)]) {
      const list = [...r]
      expect(new Set(list).size).toBe(list.length)
    }
  })

  it('F3a-01: enlaces a entidades que no existen no revientan', () => {
    const idx = buildIndex([L('a', 'ghost'), L('ghost2', 'a')])
    expect(() => neighbors(idx, ['a'], 2)).not.toThrow()
    expect(() => shortestPath(idx, 'a', 'ghost2')).not.toThrow()
  })

  it('F3a-01: ids que no están en el grafo y selección vacía dan conjunto vacío', () => {
    const idx = buildIndex([L('a', 'b')])
    expect(neighbors(idx, [], 3).size).toBe(0)
    expect(children(idx, []).size).toBe(0)
    expect(parents(idx, []).size).toBe(0)
    expect(neighbors(idx, ['nope'], 3).size).toBe(0)
    expect(children(idx, ['nope']).size).toBe(0)
  })

  it('F3a-01: propiedades de Object.prototype como ids no contaminan', () => {
    const idx = buildIndex([L('a', 'b')])
    for (const id of ['__proto__', 'constructor', 'toString', 'hasOwnProperty']) {
      expect(neighbors(idx, [id], 2).size).toBe(0)
      expect(children(idx, [id]).size).toBe(0)
    }
    const idx2 = buildIndex([L('__proto__', 'constructor')])
    expect(arr(children(idx2, ['__proto__']))).toEqual(['constructor'])
  })

  it('F3a-01: vecinos a N saltos en una cadena, con N mayor que el diámetro', () => {
    const idx = buildIndex([L('a', 'b'), L('b', 'c'), L('c', 'd')])
    expect(arr(neighbors(idx, ['a'], 1))).toEqual(['b'])
    expect(arr(neighbors(idx, ['a'], 2))).toEqual(['b', 'c'])
    expect(arr(neighbors(idx, ['a'], 3))).toEqual(['b', 'c', 'd'])
    expect(arr(neighbors(idx, ['a'], 10))).toEqual(['b', 'c', 'd'])
    expect(arr(neighbors(idx, ['a'], 1_000_000))).toEqual(['b', 'c', 'd'])
  })

  it('F3a-01: neighbors ignora la dirección (también reverse)', () => {
    const idx = buildIndex([L('a', 'b', 'reverse'), L('c', 'b', 'forward')])
    expect(arr(neighbors(idx, ['b'], 1))).toEqual(['a', 'c'])
  })

  it('F3a-01: saltos 0, negativos, NaN, Infinity y decimales no cuelgan ni lanzan', () => {
    const idx = buildIndex([L('a', 'b'), L('b', 'c')])
    for (const h of [0, -1, -100, NaN, Infinity, -Infinity, 1.5, 0.2]) {
      const r = neighbors(idx, ['a'], h)
      expect(r).toBeInstanceOf(Set)
      for (const id of r) expect(['a', 'b', 'c']).toContain(id)
    }
    expect(neighbors(idx, ['a'], 0).has('b')).toBe(false)
    expect(neighbors(idx, ['a'], -5).has('b')).toBe(false)
  })

  it('F3a-01: saltos enormes en un ciclo largo terminan rápido', () => {
    const links: RelLink[] = []
    for (let i = 0; i < 2000; i++) links.push(L(`n${i}`, `n${(i + 1) % 2000}`))
    const idx = buildIndex(links)
    const t = performance.now()
    const r = neighbors(idx, ['n0'], Number.MAX_SAFE_INTEGER)
    expect(performance.now() - t).toBeLessThan(500)
    expect(r.size).toBeGreaterThanOrEqual(1999)
  })

  it('F3a-01: varias entidades de partida no repiten ni pierden vecinos', () => {
    const idx = buildIndex([L('a', 'c'), L('b', 'c'), L('c', 'd')])
    const r = [...children(idx, ['a', 'b', 'a'])]
    expect(r.filter((x) => x === 'c')).toHaveLength(1)
    expect(arr(parents(idx, ['c', 'c']))).toEqual(['a', 'b'])
  })

  it('F3a-01: buildIndex acepta iterables de un solo uso (generador)', () => {
    function* gen() {
      yield L('a', 'b')
      yield L('b', 'c')
    }
    const idx = buildIndex(gen())
    expect(arr(neighbors(idx, ['b'], 1))).toEqual(['a', 'c'])
  })
})

describe('F3a-01 mismo tipo e invertir', () => {
  const types = new Map([['a', 'T1'], ['b', 'T1'], ['c', 'T2'], ['d', 'T1']])

  it('F3a-01: sameType reúne todas las entidades de los tipos de la selección', () => {
    expect(arr(sameType(types, ['a']))).toEqual(['a', 'b', 'd'])
    expect(arr(sameType(types, ['a', 'c']))).toEqual(['a', 'b', 'c', 'd'])
  })

  it('F3a-01: sameType con selección vacía o ids desconocidos es vacío', () => {
    expect(sameType(types, []).size).toBe(0)
    expect(sameType(types, ['ghost']).size).toBe(0)
    expect(sameType(types, ['__proto__']).size).toBe(0)
  })

  it('F3a-01: invert excluye los seleccionados y no repite', () => {
    expect(arr(invert(['a', 'b', 'c', 'c'], ['a']))).toEqual(['b', 'c'])
    expect(arr(invert(['a', 'b'], []))).toEqual(['a', 'b'])
    expect(invert(['a', 'b'], ['a', 'b']).size).toBe(0)
    expect(invert([], ['a']).size).toBe(0)
  })

  it('F3a-01: invert con ids seleccionados fuera del grafo no los inventa', () => {
    expect(arr(invert(['a', 'b'], ['zzz']))).toEqual(['a', 'b'])
  })

  it('F3a-01: invertir dos veces devuelve la selección original', () => {
    const all = ['a', 'b', 'c', 'd']
    expect(arr(invert(all, invert(all, ['a', 'c'])))).toEqual(['a', 'c'])
  })
})

describe('F3a-02 camino más corto', () => {
  it('F3a-02: de una entidad a sí misma el camino es ella sola', () => {
    const idx = buildIndex([L('a', 'b')])
    expect(shortestPath(idx, 'a', 'a')).toEqual({ nodes: ['a'], links: [] })
    expect(shortestPath(idx, 'a', 'a', { directed: true })).toEqual({ nodes: ['a'], links: [] })
  })

  it('F3a-02: sin camino devuelve null', () => {
    const idx = buildIndex([L('a', 'b'), L('c', 'd')])
    expect(shortestPath(idx, 'a', 'd')).toBeNull()
    expect(shortestPath(idx, 'a', 'ghost')).toBeNull()
    expect(shortestPath(idx, 'ghost', 'a')).toBeNull()
  })

  it('F3a-02: elige el camino de menos saltos y es consistente (nodos y enlaces)', () => {
    const links = [L('a', 'b'), L('b', 'c'), L('c', 'd'), L('a', 'x'), L('x', 'd')]
    const idx = buildIndex(links)
    const p = shortestPath(idx, 'a', 'd')!
    expect(p.nodes).toHaveLength(3)
    expect(p.links).toHaveLength(2)
    expect(p.nodes[0]).toBe('a')
    expect(p.nodes.at(-1)).toBe('d')
    expect(new Set(p.nodes).size).toBe(p.nodes.length)
    const byId = new Map(links.map((l) => [l.id, l]))
    p.links.forEach((id, i) => {
      const l = byId.get(id)!
      expect([l.source_id, l.target_id].sort()).toEqual([p.nodes[i], p.nodes[i + 1]].sort())
    })
  })

  it('F3a-02: dirigido respeta forward; sin dirigir lo ignora', () => {
    const idx = buildIndex([L('a', 'b', 'forward'), L('c', 'b', 'forward')])
    expect(shortestPath(idx, 'a', 'c')).not.toBeNull()
    expect(shortestPath(idx, 'a', 'c', { directed: true })).toBeNull()
    expect(shortestPath(idx, 'a', 'b', { directed: true })!.nodes).toEqual(['a', 'b'])
    expect(shortestPath(idx, 'b', 'a', { directed: true })).toBeNull()
  })

  it('F3a-02: dirigido con reverse recorre del destino al origen', () => {
    const idx = buildIndex([L('a', 'b', 'reverse')])
    expect(shortestPath(idx, 'b', 'a', { directed: true })!.nodes).toEqual(['b', 'a'])
    expect(shortestPath(idx, 'a', 'b', { directed: true })).toBeNull()
  })

  it('F3a-02: dirigido con both y none vale en los dos sentidos', () => {
    for (const dir of ['both', 'none']) {
      const idx = buildIndex([L('a', 'b', dir)])
      expect(shortestPath(idx, 'a', 'b', { directed: true })).not.toBeNull()
      expect(shortestPath(idx, 'b', 'a', { directed: true })).not.toBeNull()
    }
  })

  it('F3a-02: ciclos y autobucles no cuelgan', () => {
    const idx = buildIndex([L('a', 'a'), L('a', 'b'), L('b', 'c'), L('c', 'a'), L('b', 'b')])
    expect(shortestPath(idx, 'a', 'c')!.nodes).toHaveLength(2)
    expect(shortestPath(idx, 'a', 'zz')).toBeNull()
  })

  it('F3a-02: enlaces paralelos dan un camino con un solo enlace por salto', () => {
    const idx = buildIndex([L('a', 'b'), L('a', 'b'), L('a', 'b', 'reverse')])
    const p = shortestPath(idx, 'a', 'b')!
    expect(p.nodes).toEqual(['a', 'b'])
    expect(p.links).toHaveLength(1)
  })

  it('F3a-02: un id raro como __proto__ funciona como cualquier otro', () => {
    const idx = buildIndex([L('__proto__', 'constructor')])
    expect(shortestPath(idx, '__proto__', 'constructor')!.nodes).toEqual(['__proto__', 'constructor'])
    expect(shortestPath(idx, 'toString', 'constructor')).toBeNull()
  })



  it('F3a-02: una cadena de 50.000 saltos no desborda la pila', () => {
    const N = 50_000
    const links: RelLink[] = []
    for (let i = 1; i < N; i++) links.push(L(`n${i - 1}`, `n${i}`))
    const idx = buildIndex(links)
    const p = shortestPath(idx, 'n0', `n${N - 1}`)!
    expect(p.nodes).toHaveLength(N)
    expect(p.links).toHaveLength(N - 1)
  })
})
