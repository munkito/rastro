import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { ExtensionsPage } from './ExtensionsPage'

describe('Extensiones', () => {
  it('muestra servidores y paquetes en pestañas, y la de la URL manda', async () => {
    mockFetch((url) => (url === '/api/admin/packages' ? { body: { packages: [], trusted_keys: 0, generation: 1 } } : { body: [] }))
    const u = userEvent.setup()
    renderApp(<ExtensionsPage />)
    expect(screen.getByRole('heading', { level: 1, name: 'Extensiones' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Servidores remotos', selected: true })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Servidores registrados', level: 2 })).toBeInTheDocument()
    await u.click(screen.getByRole('tab', { name: 'Paquetes' }))
    expect(await screen.findByRole('heading', { name: 'Paquetes instalados', level: 2 })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Paquetes', selected: true })).toBeInTheDocument()
  })
  it('?tab=packages abre los paquetes', async () => {
    mockFetch(() => ({ body: { packages: [], trusted_keys: 0, generation: 1 } }))
    renderApp(<ExtensionsPage />, '/admin/extensions?tab=packages')
    expect(await screen.findByRole('heading', { name: 'Paquetes instalados', level: 2 })).toBeInTheDocument()
  })
})
