import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer, me } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { AgentTokensPanel } from './AgentTokensPanel'
import { caches, client, token, TOKEN } from './testkit'

afterEach(() => vi.restoreAllMocks())

const list = (items: ReturnType<typeof token>[], mcp_enabled = true) => ({ items, mcp_enabled })
const PASSWORD = 'C0ntr4señaMuyL4rga!'
const openCreate = async (u: ReturnType<typeof userEvent.setup>) => {
  await u.click(await screen.findByRole('button', { name: 'Nuevo token' }))
  return screen.getByRole('dialog', { name: 'Nuevo token de agente' })
}
const fill = async (u: ReturnType<typeof userEvent.setup>, dialog: HTMLElement, name = 'Claude Code portátil') => {
  await u.type(within(dialog).getByRole('textbox', { name: /Nombre/ }), name)
  await u.type(within(dialog).getByLabelText(/Contraseña actual/), PASSWORD)
}

describe('tokens de agente en «Mi cuenta»', () => {
  it('lista con prefijo en mono, alcance, caducidad, último uso y estado en texto', async () => {
    fakeServer({
      'GET /api/me/agent-tokens': {
        body: list([
          token({ last_used_at: new Date(Date.now() - 3600_000).toISOString() }),
          token({ id: 't2', name: 'Viejo', scope: 'read', status: 'revoked', revoked_reason: 'password_change', revoked_at: '2026-12-01T00:00:00Z' }),
          token({ id: 't3', name: 'Caducado', status: 'expired' }),
        ]),
      },
    })
    renderApp(<AgentTokensPanel />)
    expect(await screen.findByRole('cell', { name: 'Claude Code portátil' })).toBeInTheDocument()
    expect(screen.getAllByText('rst_pat_Ab3x…')[0]).toHaveClass('font-mono')
    expect(screen.getAllByText('Lectura y escritura').length).toBeGreaterThan(0)
    expect(screen.getByText('Solo lectura')).toBeInTheDocument()
    expect(screen.getByText('Activo')).toBeInTheDocument()
    expect(screen.getByText('Caducado', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText('Revocado')).toBeInTheDocument()
    expect(screen.getByText(/cambio de contraseña/)).toBeInTheDocument()
    expect(screen.getAllByText('Nunca', { selector: 'td' }).length).toBeGreaterThan(0)
    // solo el activo se puede revocar
    expect(screen.getAllByRole('button', { name: /^Revocar/ })).toHaveLength(1)
    expect(await axeViolations()).toEqual([])
  })

  it('crear: el token sale una vez en solo lectura y, al cerrar, no queda en el DOM ni en ninguna caché', async () => {
    const qc = client()
    let created = false
    const srv = fakeServer({
      'GET /api/me/agent-tokens': () => ({ body: list(created ? [token()] : []) }),
      'POST /api/me/agent-tokens': () => ((created = true), { status: 201, body: { ...token(), token: TOKEN } }),
    })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />, '/', qc)
    const dialog = await openCreate(u)
    expect(within(dialog).getByText(/sale de este equipo hacia el proveedor del modelo/)).toBeInTheDocument()
    await fill(u, dialog)
    await u.click(within(dialog).getByRole('radio', { name: /Lectura y escritura/ }))
    await u.click(within(dialog).getByRole('radio', { name: '90 días' }))
    await u.click(within(dialog).getByRole('button', { name: 'Crear token' }))
    expect(srv.sent('POST')[0]!.body).toEqual({ name: 'Claude Code portátil', scope: 'read_write', expires_in_days: 90, current_password: PASSWORD })
    const shown = await screen.findByRole('dialog', { name: 'Token creado' })
    const field = within(shown).getByRole('textbox', { name: 'Token' })
    expect(field).toHaveValue(TOKEN)
    expect(field).toHaveAttribute('readonly')
    expect(field).toHaveClass('font-mono')
    expect(within(shown).getByText(/no se volverá a mostrar/)).toBeInTheDocument()
    // «Cómo conectar» lleva el token ya puesto
    expect(shown.textContent).toContain(`Authorization: Bearer ${TOKEN}`)
    await u.click(within(shown).getByRole('button', { name: /Copiar/ }))
    expect(await within(shown).findByText('Token copiado.')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe(TOKEN)
    expect(caches(qc)).not.toContain(TOKEN)
    expect(caches(qc)).not.toContain(PASSWORD)
    await u.click(within(shown).getByRole('button', { name: 'Ya lo he guardado' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await screen.findByText('Token «Claude Code portátil» creado.')
    expect(caches(qc)).not.toContain(TOKEN)
    expect(document.body.textContent).not.toContain(TOKEN)
    expect(document.body.textContent).not.toContain(PASSWORD)
    await screen.findByRole('cell', { name: 'Claude Code portátil' })
  })

  it('Escape no destruye el token: pregunta en línea y solo «Cerrar sin copiarlo» lo borra', async () => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) }, 'POST /api/me/agent-tokens': { status: 201, body: { ...token(), token: TOKEN } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const dialog = await openCreate(u)
    await fill(u, dialog)
    await u.click(within(dialog).getByRole('button', { name: 'Crear token' }))
    await screen.findByRole('textbox', { name: 'Token' })
    await u.keyboard('{Escape}')
    expect(screen.getByRole('textbox', { name: 'Token' })).toBeInTheDocument()
    expect(screen.getByText('¿Ya lo has copiado?')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Volver al token' })).toHaveFocus()
    await u.click(screen.getByRole('button', { name: 'Cerrar sin copiarlo' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.body.textContent).not.toContain(TOKEN)
  })

  it('un viewer o un auditor solo pueden elegir lectura', async () => {
    for (const role of ['viewer', 'auditor'] as const) {
      fakeServer({ 'GET /api/auth/me': { body: me(role) }, 'GET /api/me/agent-tokens': { body: list([]) } })
      const u = userEvent.setup()
      const { unmount } = renderApp(<AgentTokensPanel />)
      const dialog = await openCreate(u)
      expect(within(dialog).getByRole('radio', { name: /Solo lectura/ })).toBeChecked()
      expect(within(dialog).getByRole('radio', { name: /Lectura y escritura/ })).toBeDisabled()
      expect(within(dialog).getByText('Tu rol solo permite crear tokens de solo lectura.')).toBeInTheDocument()
      unmount()
    }
  })

  it('valida en el cliente y enfoca el primer campo con error', async () => {
    const srv = fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const dialog = await openCreate(u)
    await u.click(within(dialog).getByRole('button', { name: 'Crear token' }))
    expect(within(dialog).getByText('Escribe un nombre para el token.')).toBeInTheDocument()
    expect(within(dialog).getByText('Escribe tu contraseña actual.')).toBeInTheDocument()
    expect(within(dialog).getByRole('textbox', { name: /Nombre/ })).toHaveAttribute('aria-invalid', 'true')
    await waitFor(() => expect(within(dialog).getByRole('textbox', { name: /Nombre/ })).toHaveFocus())
    expect(srv.sent('POST')).toHaveLength(0)
  })

  it.each([
    ['too_many_tokens', 409, /Ya tienes 10 tokens activos/],
    ['scope_not_allowed', 422, /Tu rol solo permite tokens de solo lectura/],
    ['invalid_expiry', 422, /Esa caducidad no está permitida/],
    ['rate_limited', 429, /Demasiados intentos con la contraseña/],
  ])('el código %s del contrato sale con su texto', async (detail, status, text) => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) }, 'POST /api/me/agent-tokens': { status, body: { detail } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const dialog = await openCreate(u)
    await fill(u, dialog)
    await u.click(within(dialog).getByRole('button', { name: 'Crear token' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(text)
    // el diálogo sigue abierto y la contraseña escrita se conserva para reintentar
    expect(within(dialog).getByLabelText(/Contraseña actual/)).toHaveValue(PASSWORD)
  })

  it('una contraseña mala (403 invalid_credentials) se explica bajo su campo', async () => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) }, 'POST /api/me/agent-tokens': { status: 403, body: { detail: 'invalid_credentials' } } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const dialog = await openCreate(u)
    await fill(u, dialog)
    await u.click(within(dialog).getByRole('button', { name: 'Crear token' }))
    expect(await within(dialog).findByText('La contraseña actual no es correcta.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText(/Contraseña actual/)).toHaveAttribute('aria-invalid', 'true')
  })

  it('revocar: el foco inicial está en «Cancelar», confirma con CSRF y la fila pasa a revocada', async () => {
    let revoked = false
    const srv = fakeServer({
      'GET /api/me/agent-tokens': () => ({ body: list([token(revoked ? { status: 'revoked', revoked_reason: 'user', revoked_at: '2026-12-22T00:00:00Z' } : {})]) }),
      'DELETE /api/me/agent-tokens/t1': () => ((revoked = true), { status: 204 }),
    })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    await u.click(await screen.findByRole('button', { name: /^Revocar/ }))
    const dialog = screen.getByRole('dialog', { name: /Revocar el token/ })
    expect(within(dialog).getByRole('button', { name: 'Cancelar' })).toHaveFocus()
    await u.click(within(dialog).getByRole('button', { name: 'Revocar token' }))
    await screen.findByText('Token «Claude Code portátil» revocado.')
    expect(srv.sent('DELETE')).toHaveLength(1)
    const init = srv.fn.mock.calls.find((c) => (c[1] as RequestInit | undefined)?.method === 'DELETE')![1] as RequestInit
    expect((init.headers as Record<string, string>)['X-Rastro-CSRF']).toBe('1')
    expect(await screen.findByText('Revocado')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Revocar/ })).toBeNull()
  })

  it('con MCP desactivado en el servidor, un Alert lo dice y «Nuevo token» queda deshabilitado con el motivo', async () => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([token()], false) } })
    renderApp(<AgentTokensPanel />)
    const alert = await screen.findByText(/está desactivado en este servidor/)
    expect(alert.closest('[role="status"]')).not.toBeNull()
    const btn = screen.getByRole('button', { name: 'Nuevo token' })
    expect(btn).toBeDisabled()
    expect(btn).toHaveAccessibleDescription(/desactivado en este servidor/)
    expect(await axeViolations()).toEqual([])
  })

  it('con MCP activado no hay aviso y se puede crear', async () => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) } })
    renderApp(<AgentTokensPanel />)
    expect(await screen.findByText('Todavía no has creado ningún token.')).toBeInTheDocument()
    expect(screen.queryByText(/está desactivado en este servidor/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Nuevo token' })).toBeEnabled()
  })

  it('el diálogo de crear dice que Claude solo verá los casos con «Acceso del agente»', async () => {
    fakeServer({ 'GET /api/me/agent-tokens': { body: list([]) } })
    const u = userEvent.setup()
    renderApp(<AgentTokensPanel />)
    const dialog = await openCreate(u)
    expect(within(dialog).getByText(/Claude solo verá los casos en los que actives «Acceso del agente»/)).toBeInTheDocument()
  })
})
