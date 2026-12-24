import { screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { useGraphStore } from '../../store'
import { after, dom, fact, link, net, openGraph, wrap } from './advKit'
import type { EntityFact } from './facts'
import { TypedDetail } from './TypedDetail'

afterEach(after)

const P = (t: string, s?: string) => ({ transform_id: t, source_name: s, executed_at: '2026-12-24T00:00:00Z' })
const show = async (details: EntityFact[], seed = [dom('e', { properties: { k: 'valor' } })], links = [] as ReturnType<typeof link>[]) => {
  net({ 'rastro.Domain': details })
  await openGraph(seed, links)
  wrap(<TypedDetail entity={useGraphStore.getState().engine!.model.entities.get('e')!} />)
  await screen.findByText('Dato')
}
const line = () => screen.queryAllByText(/^(Fuente: |Añadido a mano o importado)/)

describe('línea de procedencia del panel (blind)', () => {
  it('sin provenance: «Añadido a mano o importado»', async () => {
    await show([fact({ from: ['t.a'] })])
    expect(await screen.findByText('Añadido a mano o importado')).toBeInTheDocument()
  })

  it('una fuente: «Fuente: X» con el id del transform en title', async () => {
    await show([fact({ from: ['t.a'] })], [dom('e', { properties: { k: 'v' }, provenance: [P('t.a', 'RDAP')] })])
    expect(await screen.findByText('Fuente: RDAP')).toHaveAttribute('title', expect.stringContaining('t.a'))
  })

  it('«sin datos» no lleva línea de procedencia', async () => {
    await show([fact({ from: ['t.a'] })], [dom('e', { properties: {}, provenance: [P('t.a', 'RDAP')] })])
    expect(screen.getByText('sin datos')).toBeInTheDocument()
    expect(line()).toHaveLength(0)
  })

  it('exactamente 4 fuentes: todas, sin «+N»', async () => {
    const ps = ['A', 'B', 'C', 'D'].map((n) => P(`t.${n}`, `S${n}`))
    await show([fact({ from: ps.map((p) => p.transform_id) })], [dom('e', { properties: { k: 'v' }, provenance: ps })])
    const el = await screen.findByText(/^Fuente: /)
    expect(el).toHaveTextContent('Fuente: SA · SB · SC · SD')
    expect(el.textContent).not.toMatch(/\+\d/)
  })

  it('5 fuentes: 4 y «+1»; 40 fuentes: 4 y «+36»', async () => {
    for (const n of [5, 40]) {
      // nombres con ceros a la izquierda: el contrato no fija el orden, y así el orden alfabético o el de llegada coinciden
      const ps = Array.from({ length: n }, (_, i) => P(`t.${String(i).padStart(2, '0')}`, `S${String(i).padStart(2, '0')}`))
      await show([fact({ from: ps.map((p) => p.transform_id) })], [dom('e', { properties: { k: 'v' }, provenance: ps })])
      const el = await screen.findByText(/^Fuente: /)
      expect(el).toHaveTextContent(`Fuente: S00 · S01 · S02 · S03 · +${n - 4}`)
      expect(el.textContent).not.toContain('S04')
      after()
      document.body.innerHTML = ''
    }
  })

  it('nombres con HTML se pintan como texto', async () => {
    await show([fact({ from: ['t.a'] })], [dom('e', { properties: { k: 'v' }, provenance: [P('t.a', '<b>negrita</b><img src=x>')] })])
    const el = await screen.findByText(/^Fuente: /)
    expect(el.querySelector('b,img')).toBeNull()
    expect(el.textContent).toContain('<b>negrita</b>')
  })

  it('RTL y nombre larguísimo no rompen el panel', async () => {
    const long = 'L'.repeat(5000)
    await show([fact({ from: ['t.a', 't.b'] })], [dom('e', { properties: { k: 'v' }, provenance: [P('t.a', 'مصدر البيانات'), P('t.b', long)] })])
    const el = await screen.findByText(/^Fuente: /)
    expect(el.textContent).toContain('مصدر البيانات')
  })

  it('falta source_name: sigue habiendo línea y no pone «undefined»', async () => {
    await show([fact({ from: ['t.a'] })], [dom('e', { properties: { k: 'v' }, provenance: [P('t.a')] })])
    const el = await screen.findByText(/^Fuente: /)
    expect(el.textContent).not.toMatch(/undefined|null|\[object/)
    expect(el.textContent!.length).toBeGreaterThan('Fuente: '.length)
  })

  it.each([
    ['array con basura', [null, 5, 'x', {}]],
    ['objeto en vez de array', { a: 1 }],
    ['cadena', 'oops'],
    ['número', 42],
  ])('provenance malformada (%s) no rompe el panel', async (_n, prov) => {
    await show([fact({ from: ['t.a'] })], [dom('e', { properties: { k: 'valor' }, provenance: prov as unknown as unknown[] })])
    expect(screen.getByText('valor')).toBeInTheDocument()
    expect(await screen.findByText('Añadido a mano o importado')).toBeInTheDocument()
  })

  it('dato de vecinas con enlaces de procedencia mixta o ausente', async () => {
    const nf = fact({ property: undefined, from: ['t.ns'], neighbors: { types: ['rastro.Domain'], show: 'list' }, format: 'list' })
    const l1 = { ...link('l1', 'e', 'n1', 'NS'), provenance: [P('t.ns', 'DNS')] }
    await show([nf], [dom('e'), dom('n1', { value: 'a.net' }), dom('n2', { value: 'b.net' })], [l1, link('l2', 'e', 'n2', 'NS')])
    expect(await screen.findByText('Fuente: DNS')).toBeInTheDocument()
    expect(screen.queryByText('Añadido a mano o importado')).toBeNull()
  })

  it('dato de vecinas con enlaces sin procedencia: a mano', async () => {
    const nf = fact({ property: undefined, from: ['t.ns'], neighbors: { types: ['rastro.Domain'], show: 'list' }, format: 'list' })
    await show([nf], [dom('e'), dom('n1', { value: 'a.net' })], [link('l1', 'e', 'n1', 'NS')])
    expect(await screen.findByText('Añadido a mano o importado')).toBeInTheDocument()
  })
})
