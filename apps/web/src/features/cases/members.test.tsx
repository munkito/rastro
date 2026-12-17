import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { MembersSection } from './MembersSection'

function backend(lookup: { status: number; body?: unknown }) {
  return mockFetch((url, init) => {
    if (url.startsWith('/api/users/lookup')) return lookup
    if (url.endsWith('/members') && (init.method ?? 'GET') === 'GET') return { body: [] }
    return { status: 204 }
  })
}

describe('añadir miembro por nombre de usuario', () => {
  it('resuelve el nombre con lookup y añade con ese id', async () => {
    const fetchMock = backend({ status: 200, body: { id: 'u9', username: 'marta' } })
    renderApp(<MembersSection caseId="c1" canManage />)
    const u = userEvent.setup()
    const input = screen.getByLabelText('Nombre de usuario')
    expect(input).toHaveClass('font-mono')
    await u.type(input, 'marta')
    await u.click(screen.getByRole('button', { name: 'Añadir miembro' }))
    await waitFor(() => {
      const put = fetchMock.mock.calls.find((c) => String(c[0]) === '/api/cases/c1/members/u9')
      expect(put?.[1]?.method).toBe('PUT')
    })
    expect(fetchMock.mock.calls.some((c) => String(c[0]) === '/api/users/lookup?username=marta')).toBe(true)
  })

  it('si el usuario no existe muestra el mensaje traducido y no añade', async () => {
    const fetchMock = backend({ status: 404, body: { detail: 'not_found' } })
    renderApp(<MembersSection caseId="c1" canManage />)
    const u = userEvent.setup()
    await u.type(screen.getByLabelText('Nombre de usuario'), 'nadie')
    await u.click(screen.getByRole('button', { name: 'Añadir miembro' }))
    expect(await screen.findByText('No existe ese usuario.')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((c) => c[1]?.method === 'PUT')).toBe(false)
  })
})
