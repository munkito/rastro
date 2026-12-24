import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { SourceLink } from './SourceLink'

describe('enlace al código fuente (F8-09, AGPL-3.0 §13)', () => {
  it('enlaza a la URL que da /api/about y nombra la licencia', async () => {
    mockFetch((url) =>
      url === '/api/about'
        ? { body: { name: 'Rastro', version: '0.1.0', license: 'AGPL-3.0-only', source_url: 'https://git.example.org/rastro' } }
        : { status: 404, body: {} },
    )
    renderApp(<SourceLink />)
    const a = await screen.findByRole('link', { name: /Código fuente/ })
    expect(a).toHaveAttribute('href', 'https://git.example.org/rastro')
    expect(a).toHaveAttribute('rel', expect.stringContaining('noopener'))
    expect(screen.getByText(/AGPL-3\.0/)).toBeInTheDocument()
    // objetivo táctil de 44 px, como el resto de la interfaz (E2E a 375 px de check_full)
    expect(a.className).toMatch(/\bmin-h-11\b/)
  })

  it('una URL que no es http(s) no se convierte en enlace', async () => {
    mockFetch(() => ({ body: { name: 'Rastro', version: '0.1.0', license: 'AGPL-3.0-only', source_url: 'javascript:alert(1)' } }))
    renderApp(<SourceLink />)
    expect(await screen.findByText(/AGPL-3\.0/)).toBeInTheDocument()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('si /api/about falla, sigue diciendo la licencia', async () => {
    mockFetch(() => ({ status: 500, body: {} }))
    renderApp(<SourceLink />)
    expect(await screen.findByText(/AGPL-3\.0/)).toBeInTheDocument()
  })
})
