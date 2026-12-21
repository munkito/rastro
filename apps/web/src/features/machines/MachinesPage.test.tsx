import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/test/utils'
import { axeViolations, fakeServer } from './fakeServer'
import { MachinesPage } from './MachinesPage'
import { detail, summary } from './testkit'

const mine = summary({ ref: 'custom.1', source: 'custom', package: null, display_name: 'Mi huella', editable: true, version: 1 })
const broken = summary({ ref: 'core.broken', display_name: 'Rota', available: false, unavailable: [{ transform: 'core.x', code: 'disabled' }] })

afterEach(() => vi.restoreAllMocks())

describe('página de machines', () => {
  it('lista, filtra por origen y por nombre y dice qué falta a una no disponible', async () => {
    fakeServer({ 'GET /api/machines': { body: [summary(), mine, broken] } })
    renderApp(<MachinesPage />, '/machines')
    expect(await screen.findByText('Mi huella')).toBeInTheDocument()
    expect(screen.getByText(/No disponible: falta core\.x/)).toBeInTheDocument()
    const u = userEvent.setup()
    await u.selectOptions(screen.getByRole('combobox', { name: 'Origen' }), 'custom')
    expect(screen.queryByText('Huella de dominio')).toBeNull()
    expect(screen.getByText('Mi huella')).toBeInTheDocument()
    await u.selectOptions(screen.getByRole('combobox', { name: 'Origen' }), 'all')
    await u.type(screen.getByRole('searchbox', { name: 'Buscar por nombre' }), 'rota')
    expect(screen.getByText('Rota')).toBeInTheDocument()
    expect(screen.queryByText('Mi huella')).toBeNull()
  })

  it('una de paquete solo se ve y se duplica; una propia se borra tras confirmar', async () => {
    const srv = fakeServer({
      'GET /api/machines': { body: [summary(), mine] },
      'POST /api/machines/core.domain_footprint/duplicate': { status: 201, body: detail({ ref: 'custom.2', source: 'custom', package: null, display_name: 'Huella de dominio (copia)' }) },
      'DELETE /api/machines/custom.1': { status: 204 },
    })
    renderApp(<MachinesPage />, '/machines')
    await screen.findByText('Mi huella')
    expect(screen.queryByRole('button', { name: 'Borrar Huella de dominio' })).toBeNull()
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Duplicar Huella de dominio' }))
    await waitFor(() => expect(srv.sent('POST /api/machines/core.domain_footprint/duplicate')).toHaveLength(1))
    await u.click(screen.getByRole('button', { name: 'Borrar Mi huella' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('Mi huella')
    expect(srv.sent('DELETE')).toHaveLength(0)
    await u.click(within(dialog).getAllByRole('button').at(-1)!)
    await waitFor(() => expect(srv.sent('DELETE /api/machines/custom.1')).toHaveLength(1))
  })

  it('axe no encuentra fallos en la página', async () => {
    fakeServer({ 'GET /api/machines': { body: [summary(), mine, broken] } })
    renderApp(<MachinesPage />, '/machines')
    await screen.findByText('Mi huella')
    expect(await axeViolations()).toEqual([])
  })
})
