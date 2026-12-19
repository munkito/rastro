import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { GraphsSection } from '../cases/GraphsSection'
import { CATALOG } from './testCatalog'

describe('«Importar en un grafo nuevo»', () => {
  it('crea el grafo con el nombre del fichero (sin extensión), sube el fichero a ese grafo y ofrece abrirlo', async () => {
    const calls: { url: string; method: string; body: unknown }[] = []
    mockFetch((url, init) => {
      const method = init.method ?? 'GET'
      calls.push({ url, method, body: init.body })
      if (url.startsWith('/api/cases/c1/graphs') && method === 'GET') return { body: [] }
      if (url === '/api/cases/c1/graphs') return { status: 201, body: { id: 'g7', case_id: 'c1', name: 'fraude', version: 0, created_at: '' } }
      if (url.startsWith('/api/graphs/g7/imports')) {
        return { status: 201, body: { import: { id: 'i1', graph_id: 'g7', format: 'core.rastro', filename: 'fraude.rastro', size: 1, status: 'done', progress: 100, summary: { entities_created: 2 }, error: null, seq_from: 1, seq_to: 2, created_at: '' }, preview: null } }
      }
      if (url.endsWith('/catalog/entity-types')) return { body: CATALOG }
      return { body: [] }
    })
    const u = userEvent.setup({ applyAccept: false })
    renderApp(<GraphsSection caseId="c1" canEdit />)
    await u.upload(await screen.findByLabelText('Fichero con el que crear el grafo'), new File(['x'], 'fraude.rastro'))
    const create = calls.find((c) => c.method === 'POST' && c.url === '/api/cases/c1/graphs')
    await waitFor(() => expect(create).toBeDefined())
    expect(JSON.parse(String(create!.body))).toEqual({ name: 'fraude' })
    await waitFor(() => expect(calls.some((c) => c.url === '/api/graphs/g7/imports?filename=fraude.rastro')).toBe(true))
    // ya terminada: el resumen ofrece abrir el grafo nuevo
    expect(await screen.findByRole('link', { name: 'Abrir el grafo' })).toHaveAttribute('href', '/cases/c1/graphs/g7')
  })

  it('si el nombre ya existe, prueba con «(2)»', async () => {
    const names: string[] = []
    mockFetch((url, init) => {
      if (url === '/api/cases/c1/graphs' && init.method === 'POST') {
        const name = (JSON.parse(String(init.body)) as { name: string }).name
        names.push(name)
        return name === 'datos' ? { status: 409, body: { detail: 'name_taken' } } : { status: 201, body: { id: 'g8', case_id: 'c1', name, version: 0, created_at: '' } }
      }
      if (url.startsWith('/api/graphs/g8/imports')) return { status: 415, body: { detail: 'unsupported_format', info: '' } }
      return { body: [] }
    })
    const u = userEvent.setup({ applyAccept: false })
    renderApp(<GraphsSection caseId="c1" canEdit />)
    await u.upload(await screen.findByLabelText('Fichero con el que crear el grafo'), new File(['x'], 'datos.csv'))
    await waitFor(() => expect(names).toEqual(['datos', 'datos (2)']))
  })

  it('un visor no ve el botón', async () => {
    mockFetch(() => ({ body: [] }))
    renderApp(<GraphsSection caseId="c1" canEdit={false} />)
    await screen.findByText('Este caso no tiene grafos.')
    expect(screen.queryByRole('button', { name: 'Importar en un grafo nuevo' })).not.toBeInTheDocument()
  })
})
