import { QueryClient } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp, user } from '@/test/utils'
import { LoginPage } from './LoginPage'

const ui = (
  <Routes>
    <Route path="/login" element={<LoginPage />} />
    <Route path="/cases" element={<p>lista de casos</p>} />
  </Routes>
)

function body(init: RequestInit) {
  return JSON.parse(String(init.body)) as Record<string, string>
}

describe('login', () => {
  it('pide el código TOTP tras mfa_required y entra con él', async () => {
    const calls: Array<Record<string, string>> = []
    const f = mockFetch((url, init) => {
      if (url === '/api/auth/me') return { status: 401, body: { detail: 'not_authenticated' } }
      calls.push(body(init))
      return calls.length === 1 ? { status: 401, body: { detail: 'mfa_required' } } : { body: user('analyst') }
    })
    const u = userEvent.setup()
    renderApp(ui, '/login')
    await u.type(await screen.findByLabelText(/^Usuario/), 'ana')
    await u.type(screen.getByLabelText(/^Contraseña/), 'una-contraseña-larga')
    await u.click(screen.getByRole('button', { name: 'Entrar' }))

    const code = await screen.findByLabelText(/Código de verificación/)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await u.type(code, '123456')
    await u.click(screen.getByRole('button', { name: 'Verificar' }))

    expect(await screen.findByText('lista de casos')).toBeInTheDocument()
    expect(calls[0]).toEqual({ username: 'ana', password: 'una-contraseña-larga' })
    expect(calls[1]).toEqual({ username: 'ana', password: 'una-contraseña-larga', totp: '123456' })
    const post = f.mock.calls.find(([url]) => String(url) === '/api/auth/login')!
    expect(post[1]?.credentials).toBe('include')
    expect((post[1]?.headers as Record<string, string>)['X-Rastro-CSRF']).toBe('1')
  })

  it.each([
    ['invalid_credentials', 401, /Usuario o contraseña incorrectos/],
    ['rate_limited', 429, /Demasiados intentos/],
  ])('muestra %s con un texto claro', async (code, status, text) => {
    mockFetch((url) =>
      url === '/api/auth/me' ? { status: 401, body: { detail: 'not_authenticated' } } : { status, body: { detail: code } },
    )
    const u = userEvent.setup()
    renderApp(ui, '/login')
    await u.type(await screen.findByLabelText(/^Usuario/), 'ana')
    await u.type(screen.getByLabelText(/^Contraseña/), 'x')
    await u.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
  })

  it('muestra invalid_totp y se queda en el segundo paso', async () => {
    let n = 0
    mockFetch((url) => {
      if (url === '/api/auth/me') return { status: 401, body: { detail: 'not_authenticated' } }
      if (url === '/api/about') return { status: 404, body: {} } // el pie del código fuente (F8-09) no es un intento
      return { status: 401, body: { detail: n++ === 0 ? 'mfa_required' : 'invalid_totp' } }
    })
    const u = userEvent.setup()
    renderApp(ui, '/login')
    await u.type(await screen.findByLabelText(/^Usuario/), 'ana')
    await u.type(screen.getByLabelText(/^Contraseña/), 'x')
    await u.click(screen.getByRole('button', { name: 'Entrar' }))
    await u.type(await screen.findByLabelText(/Código de verificación/), '000000')
    await u.click(screen.getByRole('button', { name: 'Verificar' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/código no es válido/))
    expect(screen.getByLabelText(/Código de verificación/)).toBeInTheDocument()
  })

  it('al entrar vacía la caché del usuario anterior antes de guardar el nuevo', async () => {
    mockFetch((url) =>
      url === '/api/auth/me' ? { status: 401, body: { detail: 'not_authenticated' } } : { body: user('viewer', { username: 'bea' }) },
    )
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    client.setQueryData(['cases'], [{ id: 'c1', name: 'Caso de otro usuario' }])
    client.setQueryData(['audit', {}], [{ id: 1 }])
    const u = userEvent.setup()
    renderApp(ui, '/login', client)
    await u.type(await screen.findByLabelText(/^Usuario/), 'bea')
    await u.type(screen.getByLabelText(/^Contraseña/), 'una-contraseña-larga')
    await u.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByText('lista de casos')).toBeInTheDocument()
    expect(client.getQueryData(['cases'])).toBeUndefined()
    expect(client.getQueryData(['audit', {}])).toBeUndefined()
    expect(client.getQueryData<{ username: string }>(['me'])?.username).toBe('bea')
  })
})
