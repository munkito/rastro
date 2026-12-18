import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp, user } from '@/test/utils'
import { TransformsAdminPage } from './TransformsAdminPage'
import type { AdminTransform } from './transformsApi'

const tr = (over: Partial<AdminTransform>): AdminTransform => ({
  id: 'demo.x.keyed',
  display_name: 'Consulta con clave',
  description: '',
  set: 'dns',
  source: 'demokey',
  package: 'demo',
  enabled: true,
  own_enabled: true,
  personal_data: true,
  requires_api_key: 'demokey',
  settings_schema: { n: { type: 'integer', default: 2 } },
  default_cache_ttl: 3600,
  default_timeout: 30,
  settings: {},
  cache_ttl: null,
  timeout: null,
  user_daily_quota: null,
  user_monthly_quota: null,
  ...over,
})

function setup() {
  const calls: { url: string; method: string; body: unknown }[] = []
  mockFetch((url, init) => {
    const method = init.method ?? 'GET'
    if (method !== 'GET')
      calls.push({
        url,
        method,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      })
    if (url === '/api/auth/me') return { body: user('admin') }
    if (url === '/api/admin/transforms')
      return {
        body: {
          packages: [
            {
              id: 'demo',
              name: 'Demo',
              version: '1.0.0',
              enabled: true,
              enabled_by_default: true,
            },
          ],
          transforms: [tr({})],
        },
      }
    if (url === '/api/admin/api-keys' && method === 'GET')
      return {
        body: [
          {
            id: 'k1',
            source_id: 'demokey',
            owner: null,
            scope: 'org',
            daily_quota: 5,
            monthly_quota: null,
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
          },
        ],
      }
    if (url === '/api/me/api-key-sources') return { body: ['demokey', 'dns'] }
    return method === 'DELETE' ? { status: 204 } : { body: {} }
  })
  return calls
}

describe('Administración de transforms', () => {
  it('lista paquetes y transforms con iconos accesibles y los activa', async () => {
    const calls = setup()
    const u = userEvent.setup()
    renderApp(<TransformsAdminPage />, '/admin/transforms')
    expect(await screen.findByText('Consulta con clave', { selector: 'div' })).toBeInTheDocument()
    expect(screen.getByText('Requiere clave de API de la fuente demokey')).toBeInTheDocument()
    expect(screen.getByText('Trata datos personales')).toBeInTheDocument()
    await u.click(screen.getByRole('switch', { name: 'Activar el paquete Demo' }))
    await u.click(
      screen.getByRole('switch', {
        name: 'Activar el transform Consulta con clave',
      }),
    )
    expect(calls).toContainEqual({
      url: '/api/admin/packages/demo',
      method: 'PUT',
      body: { enabled: false },
    })
    expect(calls).toContainEqual({
      url: '/api/admin/transforms/demo.x.keyed',
      method: 'PUT',
      body: { enabled: false },
    })
  })

  it('guarda los ajustes y valida rangos sin llamar a la API', async () => {
    const calls = setup()
    const u = userEvent.setup()
    renderApp(<TransformsAdminPage />, '/admin/transforms')
    await u.click(await screen.findByRole('button', { name: /Ajustes/ }))
    await u.type(screen.getByLabelText('Tiempo máximo (segundos)'), '999')
    await u.click(screen.getByRole('button', { name: 'Guardar ajustes' }))
    expect(await screen.findByText(/entre 1 y 300/)).toBeInTheDocument()
    expect(calls).toHaveLength(0)
    await u.clear(screen.getByLabelText('Tiempo máximo (segundos)'))
    await u.type(screen.getByLabelText('Tiempo máximo (segundos)'), '60')
    await u.type(screen.getByLabelText('n'), '3')
    await u.click(screen.getByRole('button', { name: 'Guardar ajustes' }))
    await screen.findByRole('switch', { name: 'Activar el paquete Demo' })
    const put = calls.find((c) => c.url === '/api/admin/transforms/demo.x.keyed')!
    expect(put.body).toMatchObject({
      settings: { n: 23 },
      timeout: 60,
      cache_ttl: null,
    })
  })

  it('añade una clave con campo de contraseña y borra con confirmación', async () => {
    const calls = setup()
    const u = userEvent.setup()
    renderApp(<TransformsAdminPage />, '/admin/transforms')
    const secret = await screen.findByLabelText(/^Clave de API/)
    expect(secret).toHaveAttribute('type', 'password')
    expect(secret).toHaveAttribute('autocomplete', 'off')
    await screen.findByRole('option', { name: 'demokey' })
    await u.selectOptions(screen.getByLabelText('Fuente', { selector: 'select' }), 'demokey')
    await u.type(secret, 'S3CRETO')
    await u.click(screen.getByRole('button', { name: 'Guardar clave' }))
    expect(await screen.findByText('Clave guardada.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PUT' && c.url === '/api/admin/api-keys')?.body).toMatchObject({ source_id: 'demokey', secret: 'S3CRETO' })
    expect(document.body.textContent).not.toContain('S3CRETO')
    await u.click(await screen.findByRole('button', { name: /^Borrar/ }))
    const dlg = screen.getByRole('dialog')
    expect(within(dlg).getByText(/clave de la fuente demokey/)).toBeInTheDocument()
    await u.click(within(dlg).getByRole('button', { name: 'Borrar clave' }))
    await screen.findByRole('switch', { name: 'Activar el paquete Demo' })
    expect(calls).toContainEqual({
      url: '/api/admin/api-keys/demokey',
      method: 'DELETE',
      body: undefined,
    })
  })
})
