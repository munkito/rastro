import { screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { GraphModel } from '../../sync/model'
import type { Entity } from '../../sync/types'
import { after, dom, fact, link, net, openGraph, wrap } from './advKit'
import { evaluate, type EntityFact } from './facts'
import { TypedDetail } from './TypedDetail'
import { TypedBlock } from './TypedBlock'

afterEach(after)

function model(entities: Entity[], links = [] as ReturnType<typeof link>[]) {
  const m = new GraphModel()
  m.load(entities, links)
  return m
}
const nb = (over: NonNullable<EntityFact['neighbors']>, f: Partial<EntityFact> = {}) =>
  fact({ property: undefined, neighbors: over, format: 'list', ...f })
const timed = <T,>(fn: () => T): [T, number] => {
  const t = performance.now()
  const r = fn()
  return [r, performance.now() - t]
}

describe('evaluate: adversarial', () => {
  it('match inválido no lanza y no encaja nada', () => {
    const e = dom('e')
    const m = model([e, dom('n', { type_id: 'rastro.Phrase', value: '(' })], [link('l', 'e', 'n')])
    for (const match of ['(', '[', '*a', '(?<', '\\', 'a{2,1}']) {
      const r = evaluate(nb({ types: ['rastro.Phrase'], match, show: 'exists' }), e, m)
      expect(JSON.stringify(r)).not.toMatch(/"value":true/)
    }
  })

  it('regex catastrófica contra 100k caracteres sigue siendo rápida', () => {
    const e = dom('e')
    // la ventana de 512 deja 44 «a» seguidas de «b»: (a|aa)+ retrocede ~fib(44) veces si no se protege (varios segundos)
    const n = dom('n', { type_id: 'rastro.Phrase', value: 'a'.repeat(44) + 'b' + 'x'.repeat(100_000) })
    const m = model([e, n], [link('l', 'e', 'n')])
    const [, ms] = timed(() => evaluate(nb({ types: ['rastro.Phrase'], match: '^(a|aa)+$', show: 'count' }), e, m))
    expect(ms).toBeLessThan(1500)
  }, 120_000)

  it('valor de 100k caracteres con regex lineal es rápido', () => {
    const e = dom('e')
    const ns = Array.from({ length: 50 }, (_, i) => dom(`n${i}`, { type_id: 'rastro.Phrase', value: 'a'.repeat(100_000) + 'b' }))
    const m = model([e, ...ns], ns.map((n, i) => link(`l${i}`, 'e', n.id)))
    const [, ms] = timed(() => evaluate(nb({ types: ['rastro.Phrase'], match: '^a+$', show: 'count' }), e, m))
    expect(ms).toBeLessThan(1500)
  })

  it('solo mira los primeros 512 caracteres del valor', () => {
    const e = dom('e')
    const n = dom('n', { type_id: 'rastro.Phrase', value: 'x'.repeat(600) + 'needle' })
    const m = model([e, n], [link('l', 'e', 'n')])
    const r = evaluate(nb({ types: ['rastro.Phrase'], match: 'needle$', show: 'count' }), e, m)
    expect(JSON.stringify(r)).not.toMatch(/[1-9]/)
    const ok = dom('o', { type_id: 'rastro.Phrase', value: 'needle' + 'x'.repeat(600) })
    const m2 = model([e, ok], [link('l', 'e', 'o')])
    expect(JSON.stringify(evaluate(nb({ types: ['rastro.Phrase'], match: '^needle', show: 'count' }), e, m2))).toMatch(/1/)
  })

  it('autoenlace: no lanza y la entidad no es vecina de sí misma', () => {
    const e = dom('e')
    const m = model([e], [link('l', 'e', 'e')])
    const r = evaluate(nb({ types: ['rastro.Domain'], show: 'list', max: 5 }), e, m)
    expect(r.kind === 'list' ? r.items.map((i) => i.id) : []).not.toContain('e')
    const c = evaluate(nb({ types: ['rastro.Domain'], show: 'count' }), e, m)
    expect(JSON.stringify(c)).not.toMatch(/[1-9]/)
  })

  it('enlaces duplicados no repiten la vecina en la lista', () => {
    const e = dom('e')
    const m = model([e, dom('n')], [link('l1', 'e', 'n'), link('l2', 'e', 'n'), link('l3', 'n', 'e')])
    const r = evaluate(nb({ types: ['rastro.Domain'], show: 'list', max: 10 }), e, m)
    expect(r.kind).toBe('list')
    if (r.kind === 'list') expect(r.items.map((i) => i.id)).toEqual(['n'])
  })

  it('enlaces colgantes (vecina inexistente) no rompen ni cuentan', () => {
    const e = dom('e')
    const m = model([e], [link('l1', 'e', 'ghost'), link('l2', 'ghost2', 'e')])
    const r = evaluate(nb({ types: ['rastro.Domain'], show: 'list', max: 10 }), e, m)
    expect(r.kind === 'list' ? r.items : []).toHaveLength(0)
    expect(() => evaluate(nb({ types: ['rastro.Domain'], show: 'min_max', property: 'k' }), e, m)).not.toThrow()
  })

  it('10 000 vecinas: list recorta a max, count da el total y es rápido', () => {
    const e = dom('e')
    const ns = Array.from({ length: 10_000 }, (_, i) => dom(`n${i}`, { type_id: 'rastro.Port', value: String(i) }))
    const m = model([e, ...ns], ns.map((n, i) => link(`l${i}`, 'e', n.id)))
    const [r, ms] = timed(() => evaluate(nb({ types: ['rastro.Port'], show: 'list', max: 20 }), e, m))
    expect(r.kind).toBe('list')
    if (r.kind === 'list') {
      expect(r.items).toHaveLength(20)
      expect(r.more).toBe(9980)
    }
    expect(ms).toBeLessThan(1500)
    expect(JSON.stringify(evaluate(nb({ types: ['rastro.Port'], show: 'count' }), e, m))).toContain('10000')
  })

  it('formato desconocido y valores raros no lanzan', () => {
    const odd: unknown[] = [null, undefined, {}, [], { a: 1 }, [1, [2]], 1e308, NaN, '', ' ', true, Symbol.iterator.toString()]
    for (const v of odd) {
      const e = dom('e', { properties: { k: v } })
      for (const format of ['weird', 'date', 'number', 'bool', 'url', 'list', 'text']) {
        expect(() => evaluate(fact({ format: format as EntityFact['format'] }), e, model([e]))).not.toThrow()
      }
    }
  })

  it('fact sin property ni neighbors y property vacía no lanzan y salen vacíos', () => {
    const e = dom('e')
    expect(() => evaluate(fact({ property: undefined }), e, model([e]))).not.toThrow()
    expect(evaluate(fact({ property: [] }), e, model([e])).kind).toBe('empty')
  })
})

const wait = () => waitFor(() => expect(screen.getByText('Datos de esta entidad')).toBeInTheDocument())

describe('TypedDetail: valores hostiles', () => {
  it('HTML y URLs peligrosas se pintan como texto, sin enlaces ni elementos', async () => {
    const props = {
      a: '<img src=x onerror="window.__xss=1">', b: 'javascript:alert(1)', c: 'data:text/html,<script>alert(1)</script>',
      d: ' JaVaScRiPt:alert(1)', e: 'vbscript:x', f: '//evil.com',
    }
    const e = dom('e', { properties: props })
    await openGraph([e])
    const facts = Object.keys(props).map((k) => fact({ id: k, label: `L${k}`, property: [k], format: 'url' }))
    net({ 'rastro.Domain': facts })
    const { container } = wrap(<TypedDetail entity={e} />)
    await wait()
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script')).toBeNull()
    expect((window as unknown as { __xss?: number }).__xss).toBeUndefined()
    for (const a of container.querySelectorAll('a')) {
      expect(a.getAttribute('href') ?? '').toMatch(/^https?:\/\//i)
      expect(a.getAttribute('rel')).toMatch(/noopener/)
    }
    expect(container.textContent).toContain('<img src=x')
  })

  it('un enlace http válido sí es enlace y con rel seguro', async () => {
    const e = dom('e', { properties: { u: 'https://ok.example/p' } })
    await openGraph([e])
    net({ 'rastro.Domain': [fact({ property: ['u'], format: 'url' })] })
    wrap(<TypedDetail entity={e} />)
    await wait()
    const a = screen.getByRole('link', { name: /ok\.example/ })
    expect(a.getAttribute('rel')).toMatch(/noopener/)
    expect(a.getAttribute('rel')).toMatch(/noreferrer/)
  })

  it('propiedades objeto, array, número, null y vecinas con HTML no rompen el render', async () => {
    const e = dom('e', { properties: { o: { a: { b: 1 } }, arr: [1, { x: 2 }, null], n: 123456.789, z: null, big: 'y'.repeat(100_000) } })
    const n = dom('n', { type_id: 'rastro.Phrase', value: '<b onclick=1>x</b>' })
    await openGraph([e, n], [link('l', 'e', 'n')])
    const facts = [
      ...['o', 'arr', 'n', 'z', 'big'].flatMap((k) =>
        ['text', 'number', 'date', 'bool', 'url', 'list', 'weird'].map((f) => fact({ id: `${k}${f}`, label: `${k}-${f}`, property: [k], format: f as EntityFact['format'] })),
      ),
      nb({ types: ['rastro.Phrase'], show: 'list', max: 5 }, { id: 'nbr', label: 'Vecinas' }),
    ]
    net({ 'rastro.Domain': facts })
    const { container } = wrap(<TypedDetail entity={e} />)
    await wait()
    expect(container.querySelector('b')).toBeNull()
    expect(container.textContent).toContain('<b onclick=1>x</b>')
    expect(container.textContent).not.toContain('[object Object]')
  })
})

describe('abrir el panel no consulta fuentes (F6c-01)', () => {
  it('solo entity-details y transforms; nunca POST ni /runs', async () => {
    const e = dom('e')
    await openGraph([e])
    const f = [fact({ property: ['missing'], from: ['t1', 't2'] }), nb({ types: ['rastro.Port'], show: 'count' }, { id: 'p', from: ['t1'] })]
    const n = net({ 'rastro.Domain': f })
    wrap(<TypedBlock entity={e} />)
    await wait()
    await new Promise((r) => setTimeout(r, 50))
    expect(n.urls().length).toBeGreaterThan(0)
    for (const u of n.urls()) expect(u).toMatch(/\/api\/(catalog\/entity-details|transforms)/)
    expect(n.urls().some((u) => u.includes('/runs'))).toBe(false)
    expect(n.posts()).toHaveLength(0)
  })

  it('grafo de solo lectura: ningún botón de consulta', async () => {
    const e = dom('e')
    await openGraph([e], [], true)
    net({ 'rastro.Domain': [fact({ property: ['missing'], from: ['t1'] })] })
    wrap(<TypedBlock entity={e} />)
    await wait()
    expect(screen.queryByRole('button', { name: /consultar/i })).toBeNull()
  })

  it('grafo editable con from: sí hay botón (control positivo)', async () => {
    const e = dom('e')
    await openGraph([e])
    net({ 'rastro.Domain': [fact({ property: ['missing'], from: ['t1'] })] }, [])
    wrap(<TypedBlock entity={e} />)
    await wait()
    expect(screen.getAllByRole('button', { name: /consultar/i }).length).toBeGreaterThan(0)
  })
})
