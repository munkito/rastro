import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp, user } from '@/test/utils'
import { TransformsAdminPage } from './TransformsAdminPage'
import type { KeySource } from './transformsApi'

const SECRET = 'test-key-ui-123'
const src = (over: Partial<KeySource>): KeySource => ({
  source_id: 'abusech',
  package: 'threatintel',
  package_name: 'Amenazas',
  package_enabled: false,
  disclaimer: 'Uso no comercial.',
  auth: 'api_key',
  docs_url: 'https://abuse.ch/',
  key_url: 'https://auth.abuse.ch/',
  signup_url: null,
  license: 'No comercial',
  quota: 'Sin cifras',
  checkable: true,
  check_cost: 'none',
  configured: false,
  ...over,
})

function setup(opts: { result?: string; sources?: KeySource[]; pkgStatus?: number } = {}) {
  const calls: { url: string; method: string; body: unknown }[] = []
  mockFetch((url, init) => {
    const method = init.method ?? 'GET'
    const body = init.body ? JSON.parse(String(init.body)) : undefined
    if (method !== 'GET') calls.push({ url, method, body })
    if (url === '/api/auth/me') return { body: user('admin') }
    if (url === '/api/admin/transforms')
      return {
        body: {
          packages: [
            {
              id: 'threatintel',
              name: 'Amenazas',
              version: '0.1.0',
              enabled: false,
              enabled_by_default: false,
              disclaimer: 'Uso no comercial.',
            },
            {
              id: 'core',
              name: 'Núcleo',
              version: '1.0.0',
              enabled: false,
              enabled_by_default: true,
              disclaimer: null,
            },
          ],
          transforms: [],
        },
      }
    if (url === '/api/admin/key-sources')
      return {
        body: opts.sources ?? [
          src({}),
          src({
            source_id: 'evil',
            package: 'x',
            key_url: 'javascript:alert(1)',
            docs_url: null,
            checkable: false,
            check_cost: null,
          }),
        ],
      }
    if (url.endsWith('/check'))
      return {
        body: {
          source_id: 'abusech',
          result: opts.result ?? 'valid',
          stored: !body?.secret,
        },
      }
    if (url.startsWith('/api/admin/packages/') && method === 'PUT')
      return {
        status: opts.pkgStatus ?? 200,
        body: { id: 'x', enabled: true },
      }
    if (url === '/api/admin/api-keys' && method === 'PUT') return { body: { source_id: 'abusech', scope: 'org' } }
    if (url === '/api/admin/api-keys') return { body: [] }
    if (url === '/api/me/api-key-sources') return { body: [] }
    return { status: 404, body: { detail: 'not_found' } }
  })
  renderApp(<TransformsAdminPage />)
  return calls
}

describe('asistente de claves (F6b-2)', () => {
  it('enlaza a la página de la clave solo si es https y abre en otra pestaña', async () => {
    setup()
    const table = await screen.findByRole('region', {
      name: 'Asistente de claves',
    })
    const link = within(table).getByRole('link', {
      name: /Conseguir la clave abusech/,
    })
    expect(link).toHaveAttribute('href', 'https://auth.abuse.ch/')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(within(table).queryByRole('link', { name: /evil/ })).toBeNull()
  })

  it('comprueba la clave antes de guardarla y no la muestra', async () => {
    const calls = setup()
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Añadir clave abusech' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'Clave de abusech',
    })
    const save = within(dialog).getByRole('button', { name: 'Guardar' })
    expect(save).toHaveAttribute('aria-disabled', 'true')
    await u.click(save)
    expect(calls.some((c) => c.url === '/api/admin/api-keys')).toBe(false)
    await u.type(within(dialog).getByLabelText(/Clave/), SECRET)
    await u.click(within(dialog).getByRole('button', { name: 'Comprobar clave' }))
    expect(await within(dialog).findByText('La clave vale. Ya puedes guardarla.')).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/check'))?.body).toEqual({
      secret: SECRET,
    })
    await u.click(save)
    expect(calls.find((c) => c.url === '/api/admin/api-keys')?.body).toEqual({
      source_id: 'abusech',
      secret: SECRET,
    })
    expect(document.body.textContent).not.toContain(SECRET)
  })

  it('una clave rechazada no se puede guardar', async () => {
    const calls = setup({ result: 'rejected' })
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Añadir clave abusech' }))
    const dialog = await screen.findByRole('dialog')
    await u.type(within(dialog).getByLabelText(/Clave/), SECRET)
    await u.click(within(dialog).getByRole('button', { name: 'Comprobar clave' }))
    await within(dialog).findByText(/rechaza esta clave/)
    const save = within(dialog).getByRole('button', { name: 'Guardar' })
    expect(save).toHaveAttribute('aria-disabled', 'true')
    await u.click(save)
    expect(calls.some((c) => c.url === '/api/admin/api-keys')).toBe(false)
  })

  it('comprueba la clave ya guardada', async () => {
    const calls = setup({ sources: [src({ configured: true })] })
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Comprobar la clave guardada abusech' }))
    expect(await screen.findByText('Vale')).toBeInTheDocument()
    expect(screen.getByText('abusech: Vale')).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/check'))?.body).toEqual({})
  })
})

describe('fuente sin comprobación', () => {
  it('Intro guarda sin llamar a la comprobación', async () => {
    const calls = setup({ sources: [src({ source_id: 'nocheck', checkable: false, check_cost: null })] })
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Añadir clave nocheck' }))
    const dialog = await screen.findByRole('dialog')
    await u.type(within(dialog).getByLabelText(/Clave/), `${SECRET}{Enter}`)
    await screen.findByText('Clave de nocheck guardada')
    expect(calls.some((c) => c.url.endsWith('/check'))).toBe(false)
    expect(calls.find((c) => c.url === '/api/admin/api-keys')?.body).toEqual({ source_id: 'nocheck', secret: SECRET })
  })
})

describe('condiciones al activar un paquete (F6b-2, D2)', () => {
  it('pide aceptar las condiciones y manda accept_terms', async () => {
    const calls = setup()
    const u = userEvent.setup()
    await u.click(
      await screen.findByRole('switch', {
        name: 'Activar el paquete Amenazas',
      }),
    )
    const dialog = await screen.findByRole('dialog', {
      name: 'Activar Amenazas',
    })
    expect(within(dialog).getByText('Uso no comercial.')).toBeInTheDocument()
    expect(calls).toEqual([])
    await u.click(within(dialog).getByRole('button', { name: 'Activar el paquete' }))
    expect(within(dialog).getByText('Marca la casilla para aceptar las condiciones.')).toBeInTheDocument()
    expect(calls).toEqual([])
    await u.click(within(dialog).getByRole('checkbox'))
    await u.click(within(dialog).getByRole('button', { name: 'Activar el paquete' }))
    expect(calls).toEqual([
      {
        url: '/api/admin/packages/threatintel',
        method: 'PUT',
        body: { enabled: true, accept_terms: true },
      },
    ])
  })

  it('un paquete sin condiciones se activa directamente', async () => {
    const calls = setup()
    const u = userEvent.setup()
    await u.click(await screen.findByRole('switch', { name: 'Activar el paquete Núcleo' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(calls).toEqual([
      {
        url: '/api/admin/packages/core',
        method: 'PUT',
        body: { enabled: true },
      },
    ])
  })
})
