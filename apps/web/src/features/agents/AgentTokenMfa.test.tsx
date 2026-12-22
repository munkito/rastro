import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer, me } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { AgentTokensPanel } from './AgentTokensPanel'
import { client, token, TOKEN } from './testkit'

afterEach(() => vi.restoreAllMocks())

const PASSWORD = 'C0ntr4señaMuyL4rga!'
const CODE = '123456'
const mfaMe = () => ({ ...me(), mfa_enabled: true })
const base = { 'GET /api/me/agent-tokens': { body: { items: [], mcp_enabled: true } } }
const CODE_LABEL = /Código de verificación/
const open = async (u: ReturnType<typeof userEvent.setup>) => {
  await u.click(await screen.findByRole('button', { name: 'Nuevo token' }))
  const dialog = screen.getByRole('dialog', { name: 'Nuevo token de agente' })
  await u.type(within(dialog).getByRole('textbox', { name: /Nombre/ }), 'Portátil')
  await u.type(within(dialog).getByLabelText(/Contraseña actual/), PASSWORD)
  return dialog
}
const submit = (u: ReturnType<typeof userEvent.setup>, d: HTMLElement) => u.click(within(d).getByRole('button', { name: 'Crear token' }))
const created = { status: 201, body: { ...token(), token: TOKEN } }

describe('alta de token con MFA (F13)', () => {
  it('mfa_required: aparece el campo del código y se reenvía con totp y la misma contraseña', async () => {
    const qc = client()
    const srv = fakeServer({
      ...base,
      'POST /api/me/agent-tokens': (c) => ((c.body as { totp?: string }).totp ? created : { status: 403, body: { detail: 'mfa_required' } }),
    })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />, '/', qc)
    const d = await open(u)
    expect(within(d).queryByLabelText(CODE_LABEL)).toBeNull()
    await submit(u, d)
    const field = await within(d).findByLabelText(CODE_LABEL)
    expect(field).toHaveAttribute('inputmode', 'numeric')
    expect(field).toHaveAttribute('autocomplete', 'one-time-code')
    expect(field).toHaveFocus()
    expect(within(d).getByLabelText(/Contraseña actual/)).toHaveValue(PASSWORD)
    expect(within(d).queryByRole('alert')).toBeNull()
    expect(screen.getByRole('dialog', { name: 'Nuevo token de agente' })).toBeInTheDocument()
    await u.type(field, CODE)
    await submit(u, d)
    await screen.findByRole('dialog', { name: 'Token creado' })
    const posts = srv.sent('POST')
    expect(posts).toHaveLength(2)
    expect((posts[0]!.body as Record<string, unknown>).totp).toBeUndefined()
    expect(posts[1]!.body).toMatchObject({ current_password: PASSWORD, totp: CODE })
    expect(document.body.textContent).not.toContain(PASSWORD)
  })

  it('usuario con MFA: el campo sale desde el principio y el primer envío ya lleva totp', async () => {
    const srv = fakeServer({ ...base, 'GET /api/auth/me': { body: mfaMe() }, 'POST /api/me/agent-tokens': created })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await u.type(within(d).getByLabelText(CODE_LABEL), CODE)
    await submit(u, d)
    await screen.findByRole('dialog', { name: 'Token creado' })
    expect(srv.sent('POST')).toHaveLength(1)
    expect(srv.sent('POST')[0]!.body).toMatchObject({ current_password: PASSWORD, totp: CODE })
  })

  it('usuario con MFA que no escribe el código: lo pide sin llamar a la API', async () => {
    const srv = fakeServer({ ...base, 'GET /api/auth/me': { body: mfaMe() }, 'POST /api/me/agent-tokens': created })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await submit(u, d)
    expect(await within(d).findByText('Escribe el código de tu aplicación.')).toBeInTheDocument()
    expect(srv.sent('POST')).toHaveLength(0)
  })

  it('usuario sin MFA: nunca ve el campo del código y el cuerpo no lleva totp', async () => {
    const srv = fakeServer({ ...base, 'POST /api/me/agent-tokens': created })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    expect(within(d).queryByLabelText(CODE_LABEL)).toBeNull()
    await submit(u, d)
    await screen.findByRole('dialog', { name: 'Token creado' })
    expect(srv.sent('POST')[0]!.body).not.toHaveProperty('totp')
  })

  it('invalid_totp: mensaje bajo el campo, el código se borra, la contraseña se conserva y no hay pérdida de sesión', async () => {
    fakeServer({ ...base, 'GET /api/auth/me': { body: mfaMe() }, 'POST /api/me/agent-tokens': { status: 403, body: { detail: 'invalid_totp' } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await u.type(within(d).getByLabelText(CODE_LABEL), CODE)
    await submit(u, d)
    expect(await within(d).findByText(/El código no es válido o ya se usó/)).toBeInTheDocument()
    expect(within(d).getByLabelText(CODE_LABEL)).toHaveValue('')
    expect(within(d).getByLabelText(CODE_LABEL)).toHaveAttribute('aria-invalid', 'true')
    expect(within(d).getByLabelText(/Contraseña actual/)).toHaveValue(PASSWORD)
    expect(screen.getByRole('dialog', { name: 'Nuevo token de agente' })).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })

  it('rate_limited con MFA: dice 15 minutos', async () => {
    fakeServer({ ...base, 'GET /api/auth/me': { body: mfaMe() }, 'POST /api/me/agent-tokens': { status: 429, body: { detail: 'rate_limited' } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await u.type(within(d).getByLabelText(CODE_LABEL), CODE)
    await submit(u, d)
    expect(await within(d).findByText(/15 minutos/)).toBeInTheDocument()
  })

  it('not_authenticated: mensaje de sesión caducada en el diálogo', async () => {
    fakeServer({ ...base, 'POST /api/me/agent-tokens': { status: 401, body: { detail: 'not_authenticated' } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await submit(u, d)
    expect(await within(d).findByText(/Tu sesión ha caducado/)).toBeInTheDocument()
  })

  it('al cerrar sin crear, contraseña y código no quedan en el DOM; al reabrir, vacíos', async () => {
    fakeServer({ ...base, 'GET /api/auth/me': { body: mfaMe() }, 'POST /api/me/agent-tokens': { status: 403, body: { detail: 'invalid_totp' } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const d = await open(u)
    await u.type(within(d).getByLabelText(CODE_LABEL), CODE)
    await u.click(within(d).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(document.body.textContent).not.toContain(PASSWORD)
    await u.click(screen.getByRole('button', { name: 'Nuevo token' }))
    const d2 = screen.getByRole('dialog', { name: 'Nuevo token de agente' })
    expect(within(d2).getByLabelText(/Contraseña actual/)).toHaveValue('')
    expect(within(d2).getByLabelText(CODE_LABEL)).toHaveValue('')
  })
})
