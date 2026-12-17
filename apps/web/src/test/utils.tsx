import type { ReactElement } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import type { User } from '@/lib/types'

export type Handler = (url: string, init: RequestInit) => { status?: number; body?: unknown }

/** Sustituye fetch por un manejador; registra las llamadas para poder inspeccionarlas. */
export function mockFetch(handler: Handler) {
  const fn = vi.fn(async (url: string | URL | Request, init: RequestInit = {}) => {
    const { status = 200, body } = handler(String(url), init)
    return new Response(status === 204 || body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

export function renderApp(
  ui: ReactElement,
  route = '/',
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

export const user = (role: User['role'], extra: Partial<User> = {}): User => ({
  id: 'u1',
  username: 'ana',
  role,
  mfa_enabled: false,
  disabled: false,
  locale: 'es',
  created_at: '2026-01-01T00:00:00Z',
  ...extra,
})
