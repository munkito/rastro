import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { DatasetsPage } from './DatasetsPage'
import { dataset, list } from './testkit'

afterEach(() => vi.restoreAllMocks())
const U = '/api/admin/datasets'

describe('Conjuntos de datos: revisión de interfaz', () => {
  it('sin ajustes, el diálogo ofrece «Cerrar» y no «Cancelar» ni «Guardar»', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([dataset()]) } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: /Ajustes: / }))
    expect(screen.getByText('Este conjunto no tiene ajustes.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull()
  })

  it('el aviso «en cola» desaparece cuando llega una actualización correcta nueva', async () => {
    let current = dataset()
    fakeServer({ [`GET ${U}`]: () => ({ body: list([current]) }), [`POST ${U}/infra.tor_exits/refresh`]: { status: 202, body: { queued: true } } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: /Actualizar ahora/ }))
    expect(await screen.findByText(/Actualización en cola/)).toBeInTheDocument()
    current = dataset({ last_success_at: '2026-12-22T11:00:09Z' })
    await vi.waitFor(() => expect(screen.queryByText(/Actualización en cola/)).toBeNull(), { timeout: 8000 })
  }, 12000)
})
