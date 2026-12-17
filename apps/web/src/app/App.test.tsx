import { QueryClient } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { api } from '@/lib/api'
import { mockFetch, renderApp, user } from '@/test/utils'
import { App } from './App'

describe('App', () => {
  it('pone el título de cada pantalla y mueve el foco a <main> solo al navegar', async () => {
    mockFetch((url) => (url === '/api/auth/me' ? { body: user('analyst') } : { body: [] }))
    renderApp(<App />, '/cases')
    await screen.findByRole('heading', { name: 'Casos' })
    expect(document.title).toBe('Casos · Rastro')
    expect(screen.getByRole('main')).not.toHaveFocus()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Mi cuenta' }))
    await screen.findByRole('heading', { name: 'Mi cuenta' })
    expect(document.title).toBe('Mi cuenta · Rastro')
    expect(screen.getByRole('main')).toHaveFocus()
  })

  it('al recibir un 401 vacía la caché antes de llevar al login (sin datos del usuario anterior)', async () => {
    let expired = false
    mockFetch((url) => {
      if (expired) return { status: 401, body: { detail: 'not_authenticated' } }
      if (url === '/api/auth/me') return { body: user('admin') }
      if (url.startsWith('/api/cases')) return { body: [{ id: 'c1', name: 'Caso secreto de A', status: 'open', tags: [] }] }
      return { body: [] }
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(['users'], [user('admin')])
    renderApp(<App />, '/cases', client)
    await screen.findByText('Caso secreto de A')
    expired = true
    await expect(api('/cases')).rejects.toMatchObject({ status: 401 })
    await waitFor(() => expect(screen.queryByText('Caso secreto de A')).not.toBeInTheDocument())
    expect(client.getQueryData(['cases'])).toBeUndefined()
    expect(client.getQueryData(['users'])).toBeUndefined()
    expect(await screen.findByRole('button', { name: 'Entrar' })).toBeInTheDocument()
  })
})
