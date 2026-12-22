import { screen, within } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import type { AgentRequest } from './api'
import { AgentRequestsPage } from './AgentRequestsPage'
import { request } from './testkit'

afterEach(() => vi.restoreAllMocks())

const { entities: _e, ...base } = request()
void _e
const item = (over: Partial<AgentRequest> = {}): AgentRequest => ({ ...base, entity_count: 1, ...over })
const open = () =>
  renderApp(
    <Routes>
      <Route path="/agent-requests" element={<AgentRequestsPage />} />
    </Routes>,
    '/agent-requests?request=r1',
  )
const list = (...items: AgentRequest[]) => ({ 'GET /api/agent-requests?': { body: { items, pending: items.length } } })
const APPROVE = 'Aprobar y ejecutar'

describe('la persona ve exactamente sobre qué entidades se ejecutaría (docs/api/F7.md §2.2)', () => {
  it('sin acceso al caso (access_lost), no dice «Ninguna entidad», explica por qué y no deja aprobar', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ access_lost: true, graph_name: null, entities: [], entity_count: 3 }) },
      ...list(item({ access_lost: true, graph_name: null, entity_count: 3 })),
    })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/Ya no tienes acceso a este caso/)).toBeInTheDocument()
    expect(within(dialog).queryByText('Ninguna entidad')).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: APPROVE })).toBeDisabled()
    // se puede rechazar igualmente
    expect(within(dialog).getByRole('button', { name: 'Rechazar' })).toBeEnabled()
    // sin nombre de grafo no hay un enlace vacío
    expect(within(dialog).queryByRole('link', { name: '' })).not.toBeInTheDocument()
  })

  it('si el detalle trae menos entidades que su recuento, no deja aprobar', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ entity_count: 5 }) },
      ...list(item({ entity_count: 5 })),
    })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/No se puede aprobar sin ver las entidades/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: APPROVE })).toBeDisabled()
  })
})
