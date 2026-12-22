import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CaseDetailPage } from './CaseDetailPage'
import { axeViolations, fakeServer, me } from '@/features/machines/fakeServer'
import type { Case, CaseRole, GlobalRole } from '@/lib/types'
import { renderApp } from '@/test/utils'

afterEach(() => vi.restoreAllMocks())

const theCase = (my_role: CaseRole | null, agent_access = false): Case => ({
  id: 'c1', name: 'Caso uno', description: null, purpose: 'Investigar', legal_basis: 'consent', balancing_text: null,
  review_date: null, retention_until: '2999-01-01', status: 'open', tags: [], created_by: 'u1', created_at: '2026-01-01T00:00:00Z', my_role, agent_access,
})
const open = (c: Case, role: GlobalRole = 'analyst', extra: Parameters<typeof fakeServer>[0] = {}) => {
  const srv = fakeServer({ 'GET /api/auth/me': { body: me(role) }, 'GET /api/cases/c1/graphs': { body: [] }, 'GET /api/cases/c1/members': { body: [] }, 'GET /api/cases/c1': { body: c }, ...extra })
  renderApp(
    <Routes>
      <Route path="/cases/:id" element={<CaseDetailPage />} />
    </Routes>,
    '/cases/c1',
  )
  return srv
}
const sw = () => screen.findByRole('switch', { name: 'Acceso del agente' })

describe('«Acceso del agente» del caso', () => {
  it('el dueño lo ve apagado por defecto, con la frase sobre el proveedor del modelo, y lo enciende con PATCH', async () => {
    const srv = open(theCase('owner'), 'analyst', { 'PATCH /api/cases/c1': { body: theCase('owner', true) } })
    const u = userEvent.setup()
    const s = await sw()
    expect(s).not.toBeChecked()
    expect(s).toBeEnabled()
    expect(s).toHaveAccessibleDescription(/enviado al proveedor del modelo|se envía al proveedor del modelo/)
    await u.click(s)
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
    expect(srv.sent('PATCH')[0]!.body).toEqual({ agent_access: true })
    expect(await sw()).toBeChecked()
    expect(await axeViolations()).toEqual([])
  })

  it('con teclado: Espacio lo cambia', async () => {
    const srv = open(theCase('owner'), 'analyst', { 'PATCH /api/cases/c1': { body: theCase('owner', true) } })
    const u = userEvent.setup()
    ;(await sw()).focus()
    await u.keyboard(' ')
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
  })

  it('un admin que no es miembro puede cambiarlo', async () => {
    open(theCase(null), 'admin')
    expect(await sw()).toBeEnabled()
  })

  it.each(['editor', 'viewer'] as const)('un %s no lo puede cambiar: desactivado, con la explicación', async (my) => {
    const srv = open(theCase(my, true))
    const s = await sw()
    expect(s).toBeDisabled()
    expect(s).toBeChecked()
    expect(s).toHaveAccessibleDescription(/Solo el dueño del caso o un administrador/)
    expect(s.closest('[title]')).toHaveAttribute('title', expect.stringContaining('Solo el dueño'))
    expect(srv.sent('PATCH')).toHaveLength(0)
    expect(await axeViolations()).toEqual([])
  })

  it('si el servidor responde 403, el interruptor vuelve atrás y se explica', async () => {
    open(theCase('owner'), 'analyst', { 'PATCH /api/cases/c1': { status: 403, body: { detail: 'forbidden' } } })
    const u = userEvent.setup()
    await u.click(await sw())
    expect(await screen.findByText('No tienes permiso para cambiar el acceso del agente en este caso.')).toBeInTheDocument()
    expect(await sw()).not.toBeChecked()
  })

  it('un fallo de red también deshace el cambio, con un mensaje genérico', async () => {
    open(theCase('owner', true), 'analyst', { 'PATCH /api/cases/c1': { status: 500, body: { detail: 'boom' } } })
    const u = userEvent.setup()
    await u.click(await sw())
    expect(await screen.findByText('No se pudo cambiar el acceso del agente. Inténtalo de nuevo.')).toBeInTheDocument()
    expect(await sw()).toBeChecked()
  })
})
