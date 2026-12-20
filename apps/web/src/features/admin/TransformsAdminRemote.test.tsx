import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { TransformsAdminPage } from './TransformsAdminPage'
import type { AdminTransform } from './transformsApi'

const base: AdminTransform = {
  id: 'x', display_name: 'X', description: '', set: 'dns', source: 's', package: 'demo', enabled: true, own_enabled: true, personal_data: false,
  active: false, remote: false, server: null, requires_api_key: null, settings_schema: {}, default_cache_ttl: 3600, default_timeout: 30, settings: {},
  cache_ttl: null, timeout: null, user_daily_quota: null, user_monthly_quota: null,
}

describe('Administración de transforms: remotos', () => {
  it('agrupa los remotos por servidor bajo su set remote.<servidor> y los marca con el chip', async () => {
    mockFetch((url) => {
      if (url === '/api/admin/transforms')
        return {
          body: {
            packages: [{ id: 'demo', name: 'Demo', version: '1.0.0', enabled: true, enabled_by_default: true }],
            transforms: [
              { ...base, id: 'demo.local', display_name: 'Local' },
              { ...base, id: 'remote.ejemplo.a', display_name: 'Remoto A', set: 'remote.ejemplo', source: 'Remoto: ejemplo', package: 'remote.ejemplo', remote: true, server: 'ejemplo' },
              { ...base, id: 'remote.ejemplo.b', display_name: 'Remoto B', set: 'remote.ejemplo', source: 'Remoto: ejemplo', package: 'remote.ejemplo', remote: true, server: 'ejemplo', active: true },
            ],
          },
        }
      return { body: [] }
    })
    renderApp(<TransformsAdminPage />, '/admin/transforms')
    expect(await screen.findByRole('heading', { name: 'Servidor remoto ejemplo' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Set remote.ejemplo' })).toBeInTheDocument()
    const table = screen.getByRole('region', { name: 'ejemplo / remote.ejemplo' })
    expect(within(table).getAllByText('Remoto: servidor ejemplo')).toHaveLength(2)
    expect(within(table).getByText('Deja rastro')).toBeInTheDocument()
    // El local no lleva chip de origen y no se mezcla con los remotos.
    const local = screen.getByRole('region', { name: 'Demo / dns' })
    expect(within(local).queryByText('Remoto: servidor ejemplo')).toBeNull()
    expect(within(local).queryByText('Remoto A')).toBeNull()
  })
})
