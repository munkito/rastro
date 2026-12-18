import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp, user } from '@/test/utils'
import { AccountPage } from './AccountPage'

describe('MFA en Mi cuenta', () => {
  it('pide la contraseña actual y la envía a mfa/setup', async () => {
    const f = mockFetch((url) => {
      if (url === '/api/auth/me') return { body: user('analyst') }
      return {
        body: {
          secret: 'JBSWY3DPEHPK3PXP',
          otpauth_uri: 'otpauth://totp/Rastro:ana?secret=JBSWY3DPEHPK3PXP',
        },
      }
    })
    const u = userEvent.setup()
    renderApp(<AccountPage />, '/account')
    const pw = await screen.findByLabelText(/^Confirma tu contraseña/)
    await u.type(pw, 'mi-clave-actual-1')
    await u.click(screen.getByRole('button', { name: 'Activar MFA' }))
    expect(await screen.findByText('JBSWY3DPEHPK3PXP')).toBeInTheDocument()
    const setup = f.mock.calls.find(([url]) => String(url) === '/api/auth/mfa/setup')!
    expect(JSON.parse(String(setup[1]?.body))).toEqual({
      password: 'mi-clave-actual-1',
    })
    expect(screen.getByLabelText(/Código actual/)).toHaveFocus()
  })

  it('una contraseña incorrecta muestra el error y no cierra la sesión en la interfaz', async () => {
    mockFetch((url) => {
      if (url === '/api/auth/me') return { body: user('analyst') }
      return { status: 401, body: { detail: 'invalid_credentials' } }
    })
    const u = userEvent.setup()
    renderApp(<AccountPage />, '/account')
    const pw = await screen.findByLabelText(/^Confirma tu contraseña/)
    await u.type(pw, 'mala-clave-xxxx')
    await u.click(screen.getByRole('button', { name: 'Activar MFA' }))
    expect(await screen.findByText(/La contraseña actual no es correcta/)).toBeInTheDocument()
    expect(pw).toHaveAttribute('aria-invalid', 'true')
    expect(pw).toHaveFocus()
    expect(screen.getByLabelText(/^Contraseña actual/)).toBeInTheDocument()
  })

  it('sin contraseña no llama a la API y marca el campo', async () => {
    const f = mockFetch((url) => (url === '/api/auth/me' ? { body: user('analyst') } : { body: {} }))
    const u = userEvent.setup()
    renderApp(<AccountPage />, '/account')
    await u.click(await screen.findByRole('button', { name: 'Activar MFA' }))
    expect(await screen.findByText(/Escribe tu contraseña/)).toBeInTheDocument()
    expect(f.mock.calls.some(([url]) => String(url) === '/api/auth/mfa/setup')).toBe(false)
  })
})

describe('Mis claves de API', () => {
  it('usa /api/me/api-keys y no muestra el secreto', async () => {
    const calls: string[] = []
    mockFetch((url, init) => {
      if (init.method && init.method !== 'GET') calls.push(`${init.method} ${url}`)
      if (url === '/api/auth/me') return { body: user('analyst') }
      if (url === '/api/me/api-keys' && (init.method ?? 'GET') === 'GET') return { body: [] }
      if (url === '/api/me/api-key-sources') return { body: ['demokey'] }
      return { body: {} }
    })
    const u = userEvent.setup()
    renderApp(<AccountPage />, '/account')
    expect(await screen.findByText('No tienes claves propias.')).toBeInTheDocument()
    await screen.findByRole('option', { name: 'demokey' })
    await u.selectOptions(screen.getByLabelText('Fuente', { selector: 'select' }), 'demokey')
    await u.type(screen.getByLabelText(/^Clave de API/), 'MI-SECRETO')
    await u.click(screen.getByRole('button', { name: 'Guardar mi clave' }))
    expect(await screen.findByText('Clave guardada.')).toBeInTheDocument()
    expect(calls).toContain('PUT /api/me/api-keys')
    expect(document.body.textContent).not.toContain('MI-SECRETO')
  })
})
