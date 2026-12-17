import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { GraphsSection } from './GraphsSection'

describe('lista de grafos del caso', () => {
  it('cada grafo enlaza a su lienzo', async () => {
    mockFetch(() => ({ body: [{ id: 'g9', case_id: 'c1', name: 'Fraude', version: 1, created_at: '' }] }))
    renderApp(<GraphsSection caseId="c1" canEdit />)
    const link = await screen.findByRole('link', { name: 'Abrir el grafo Fraude' })
    expect(link).toHaveAttribute('href', '/cases/c1/graphs/g9')
  })
})
