import { describe, expect, it } from 'vitest'
import { buildIndex, children, invert, neighbors, parents, sameType, shortestPath, type RelLink } from './relations'

const L = (id: string, s: string, t: string, direction = 'forward'): RelLink => ({ id, source_id: s, target_id: t, direction })
const sorted = (x: Iterable<string>) => [...x].sort()

// a → b → c → d ; e — b (sin dirección) ; f ↔ c ; g aislado ; h ← d (reverse: d es hijo de h)
const links = [L('ab', 'a', 'b'), L('bc', 'b', 'c'), L('cd', 'c', 'd'), L('eb', 'e', 'b', 'none'), L('fc', 'f', 'c', 'both'), L('dh', 'd', 'h', 'reverse')]
const idx = buildIndex(links)

describe('padres e hijos (F3a-01)', () => {
  it('siguen la dirección; none y both valen en los dos sentidos', () => {
    expect(sorted(parents(idx, ['b']))).toEqual(['a', 'e'])
    expect(sorted(children(idx, ['b']))).toEqual(['c', 'e'])
    expect(sorted(parents(idx, ['c']))).toEqual(['b', 'f'])
    expect(sorted(children(idx, ['c']))).toEqual(['d', 'f'])
  })
  it('reverse invierte el papel de origen y destino', () => {
    expect(sorted(parents(idx, ['d']))).toEqual(['c', 'h'])
    expect(sorted(children(idx, ['h']))).toEqual(['d'])
    expect(sorted(children(idx, ['d']))).toEqual([])
  })
  it('no incluye la propia selección ni ids desconocidos', () => {
    expect(sorted(children(idx, ['a', 'b']))).toEqual(['c', 'e'])
    expect(sorted(parents(idx, ['zzz']))).toEqual([])
  })
})

describe('vecinos a N saltos (F3a-01)', () => {
  it('1 salto ignora la dirección', () => {
    expect(sorted(neighbors(idx, ['c'], 1))).toEqual(['b', 'd', 'f'])
  })
  it('N saltos acumula sin repetir y sin incluir el origen', () => {
    expect(sorted(neighbors(idx, ['a'], 2))).toEqual(['b', 'c', 'e'])
    expect(sorted(neighbors(idx, ['a'], 99))).toEqual(['b', 'c', 'd', 'e', 'f', 'h'])
  })
  it('0 saltos o menos no da nada; los aislados no tienen vecinos', () => {
    expect([...neighbors(idx, ['a'], 0)]).toEqual([])
    expect([...neighbors(idx, ['g'], 3)]).toEqual([])
  })
})

describe('mismo tipo e invertir', () => {
  const types = new Map([
    ['a', 'rastro.Domain'],
    ['b', 'rastro.IPv4Address'],
    ['c', 'rastro.Domain'],
  ])
  it('todas las del mismo tipo que alguna seleccionada, incluida la selección', () => {
    expect(sorted(sameType(types, ['a']))).toEqual(['a', 'c'])
    expect(sorted(sameType(types, ['zzz']))).toEqual([])
  })
  it('invertir devuelve lo no seleccionado', () => {
    expect(sorted(invert(['a', 'b', 'c'], ['b']))).toEqual(['a', 'c'])
  })
})

describe('camino más corto (F3a-02)', () => {
  it('sin dirección encuentra el de menos saltos, con sus enlaces', () => {
    const p = shortestPath(idx, 'a', 'h')!
    expect(p.nodes).toEqual(['a', 'b', 'c', 'd', 'h'])
    expect(p.links).toEqual(['ab', 'bc', 'cd', 'dh'])
  })
  it('con dirección respeta forward/reverse y usa both y none en los dos sentidos', () => {
    expect(shortestPath(idx, 'd', 'a', { directed: true })).toBeNull()
    expect(shortestPath(idx, 'h', 'd', { directed: true })!.nodes).toEqual(['h', 'd'])
    expect(shortestPath(idx, 'd', 'h', { directed: true })).toBeNull()
    expect(shortestPath(idx, 'c', 'f', { directed: true })!.nodes).toEqual(['c', 'f'])
    expect(shortestPath(idx, 'b', 'e', { directed: true })!.nodes).toEqual(['b', 'e'])
  })
  it('a sí misma es un camino de un nodo; sin camino o ids desconocidos, null', () => {
    expect(shortestPath(idx, 'a', 'a')).toEqual({ nodes: ['a'], links: [] })
    expect(shortestPath(idx, 'a', 'g')).toBeNull()
    expect(shortestPath(idx, 'a', 'nope')).toBeNull()
  })
  it('con ciclos y enlaces paralelos termina y no repite nodos', () => {
    const cyc = buildIndex([L('1', 'x', 'y'), L('2', 'y', 'x'), L('3', 'y', 'z'), L('4', 'x', 'y'), L('5', 'z', 'x')])
    const p = shortestPath(cyc, 'x', 'z')!
    expect(p.nodes.length).toBe(2)
    expect(new Set(p.nodes).size).toBe(p.nodes.length)
  })
  it('una autoconexión no rompe nada', () => {
    const self = buildIndex([L('s', 'x', 'x'), L('xy', 'x', 'y')])
    expect(shortestPath(self, 'x', 'y')!.nodes).toEqual(['x', 'y'])
    expect([...neighbors(self, ['x'], 1)]).toEqual(['y'])
  })
  it('50.000 entidades en cadena responden en menos de 200 ms', () => {
    const n = 50_000
    const big: RelLink[] = []
    for (let i = 1; i < n; i++) big.push(L(`l${i}`, `n${i - 1}`, `n${i}`))
    for (let i = 0; i < 50_000; i++) big.push(L(`r${i}`, `n${i % n}`, `n${(i * 7919) % n}`))
    // la mejor de 3 medidas: con todos los ficheros de prueba en paralelo, una sola mide la CPU compartida
    let best = Infinity
    let p = null
    for (let k = 0; k < 3; k++) {
      const t = performance.now()
      p = shortestPath(buildIndex(big), 'n0', `n${n - 1}`)
      best = Math.min(best, performance.now() - t)
    }
    expect(best).toBeLessThan(200)
    expect(p).not.toBeNull()
  })
})
