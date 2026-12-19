import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { groupHits, type SearchHit } from './api'
import { SearchPage } from './SearchPage'

const hit = (o: Partial<SearchHit>): SearchHit => ({
  case_id: 'c1', case_name: 'Caso A', graph_id: 'g1', graph_name: 'Grafo 1', entity_id: 'e1', type_id: 'rastro.Domain', value: 'example.com', score: 1, ...o,
})

afterEach(() => vi.unstubAllGlobals())

describe('groupHits', () => {
  it('agrupa por caso y grafo y conserva el orden de relevancia', () => {
    const g = groupHits([hit({ entity_id: 'a' }), hit({ entity_id: 'b', graph_id: 'g2', graph_name: 'Grafo 2' }), hit({ entity_id: 'c' })])
    expect(g.map((x) => [x.graph_id, x.hits.map((h) => h.entity_id)])).toEqual([['g1', ['a', 'c']], ['g2', ['b']]])
  })
})

describe('página «Buscar»', () => {
  const setup = (search: (q: string) => { status?: number; body?: unknown }) => {
    const calls: string[] = []
    mockFetch((url) => {
      if (url.includes('/catalog')) return { body: { types: [{ id: 'rastro.Domain', display_name: 'Dominio', display_name_en: 'Domain' }], categories: [] } }
      if (url.includes('/search')) {
        const q = new URL(url, 'http://x').searchParams.get('q') ?? ''
        calls.push(q)
        return search(q)
      }
      return { status: 404, body: {} }
    })
    return calls
  }

  it('no busca al teclear; al enviar, enlaza cada resultado con su grafo y la entidad', async () => {
    const calls = setup(() => ({ body: { results: [hit({ entity_id: 'e 1' })], truncated: true } }))
    const u = userEvent.setup()
    renderApp(<SearchPage />, '/search')
    await u.type(screen.getByLabelText('Valor que buscas'), 'exam')
    expect(calls).toEqual([])
    await u.click(screen.getByRole('button', { name: 'Buscar' }))
    const link = await screen.findByRole('link', { name: 'example.com, Dominio, en Caso A · Grafo 1' })
    expect(link).toHaveAttribute('href', '/cases/c1/graphs/g1?entity=e%201')
    expect(calls).toEqual(['exam'])
    expect(screen.getByText(/1 resultado\. .*Hay más/)).toBeInTheDocument()
    expect(within(link).getByText('exam').tagName).toBe('MARK')
  })

  it('con menos de 3 caracteres no deja buscar y lo explica', async () => {
    const calls = setup(() => ({ body: { results: [], truncated: false } }))
    const u = userEvent.setup()
    renderApp(<SearchPage />, '/search')
    await u.type(screen.getByLabelText('Valor que buscas'), 'ab')
    expect(screen.getByText('Escribe al menos 3 caracteres')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Buscar' })).toBeDisabled()
    expect(calls).toEqual([])
  })

  it('sin resultados lo dice; con 429 explica que hay que esperar', async () => {
    setup((q) => (q === 'mucho' ? { status: 429, body: { error: { code: 'rate_limited' } } } : { body: { results: [], truncated: false } }))
    renderApp(<SearchPage />, '/search?q=nada')
    expect(await screen.findByText('Nada coincide con «nada» en tus casos abiertos.')).toBeInTheDocument()
    renderApp(<SearchPage />, '/search?q=mucho')
    await waitFor(() => expect(screen.getByText(/Espera un minuto/)).toBeInTheDocument())
  })
})

describe('repetir la búsqueda', () => {
  it('pulsar «Buscar» con el mismo texto vuelve a preguntar (p. ej. tras esperar a un 429)', async () => {
    const calls: string[] = []
    mockFetch((url) => {
      if (url.includes('/search')) return (calls.push(url), { status: 429, body: {} })
      return { body: { types: [], categories: [] } }
    })
    const u = userEvent.setup()
    renderApp(<SearchPage />, '/search?q=mucho')
    await screen.findByText(/Espera un minuto/)
    await u.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => expect(calls).toHaveLength(2))
  })
})
