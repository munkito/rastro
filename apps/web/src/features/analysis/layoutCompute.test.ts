import { describe, expect, it } from 'vitest'
import { computeLayout, ELK_MAX_NODES, LayoutError, organic } from './layoutCompute'
import type { LayoutNode } from './layouts'

const N = (id: string, over: Partial<LayoutNode> = {}): LayoutNode => ({ id, x: Math.random() * 100, y: Math.random() * 100, type: 't', value: id, pinned: false, ...over })

describe('layouts en el worker (F3a-07)', () => {
  it('orgánico: separa los nodos, no mueve fijadas y para cuando se pide', async () => {
    const ns = Array.from({ length: 40 }, (_, i) => N(`n${i}`))
    ns[0] = N('n0', { pinned: true, x: 5, y: 5 })
    const es = ns.slice(1).map((n, i) => ({ source: n.id, target: `n${i}` }))
    let steps = 0
    const pos = await organic(ns, es, () => ++steps < 3)
    expect(steps).toBe(3)
    expect(pos.has('n0')).toBe(false)
    expect(pos.size).toBe(39)
    for (const p of pos.values()) expect(Number.isFinite(p.x) && Number.isFinite(p.y)).toBe(true)
  })
  it('orgánico con todos los nodos en el mismo punto no da NaN', async () => {
    const ns = Array.from({ length: 10 }, (_, i) => N(`n${i}`, { x: 0, y: 0 }))
    const pos = await organic(ns, [{ source: 'n0', target: 'n1' }], () => true)
    for (const p of pos.values()) expect(Number.isFinite(p.x)).toBe(true)
    expect(new Set([...pos.values()].map((p) => `${Math.round(p.x)},${Math.round(p.y)}`)).size).toBe(10)
  })
  it('jerárquico hacia abajo: el padre queda por encima del hijo (en sigma la y crece hacia arriba)', async () => {
    const ns = [N('a'), N('b'), N('c')]
    const pos = await computeLayout({ kind: 'hierarchical', nodes: ns, edges: [{ source: 'a', target: 'b' }, { source: 'b', target: 'c' }], direction: 'DOWN' })
    expect(pos.get('a')!.y).toBeGreaterThan(pos.get('b')!.y)
    expect(pos.get('b')!.y).toBeGreaterThan(pos.get('c')!.y)
  })
  it('jerárquico: hermanos con etiquetas largas no se pisan (icono + etiqueta a la derecha)', async () => {
    const kids = Array.from({ length: 8 }, (_, i) => N(`hijo-con-nombre-largo-${i}@example.com`))
    const nodes = [N('raiz'), ...kids]
    const p = await computeLayout({ kind: 'hierarchical', direction: 'DOWN', nodes, edges: kids.map((k) => ({ source: 'raiz', target: k.id })) })
    const xs = kids.map((k) => p.get(k.id)!.x).sort((a, b) => a - b)
    // la etiqueta mide ~7 unidades por carácter a zoom 1: cada hermano empieza después de la etiqueta del anterior
    const need = 30 + kids[0]!.value.length * 6
    for (let i = 1; i < xs.length; i++) expect(xs[i]! - xs[i - 1]!).toBeGreaterThanOrEqual(need)
  })
  it('ortogonal hacia la derecha: el padre queda a la izquierda', async () => {
    const pos = await computeLayout({ kind: 'orthogonal', nodes: [N('a'), N('b')], edges: [{ source: 'a', target: 'b' }], direction: 'RIGHT' })
    expect(pos.get('a')!.x).toBeLessThan(pos.get('b')!.x)
  })
  it('ELK por encima del límite se niega con too_big', async () => {
    const ns = Array.from({ length: ELK_MAX_NODES + 1 }, (_, i) => N(`n${i}`))
    await expect(computeLayout({ kind: 'hierarchical', nodes: ns, edges: [] })).rejects.toEqual(new LayoutError('too_big'))
  })
  it('enlaces a nodos que no están o autoconexiones no rompen', async () => {
    const pos = await computeLayout({ kind: 'hierarchical', nodes: [N('a'), N('b')], edges: [{ source: 'a', target: 'zz' }, { source: 'a', target: 'a' }] })
    expect(pos.size).toBe(2)
    const pos2 = await organic([N('a'), N('b')], [{ source: 'a', target: 'zz' }, { source: 'b', target: 'b' }])
    expect(pos2.size).toBe(2)
  })
})
