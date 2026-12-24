import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { AuditPage } from './AuditPage'

afterEach(() => vi.restoreAllMocks())

describe('exportar la auditoría (F8-04)', () => {
  it('los enlaces de descarga llevan los filtros de la página', async () => {
    fakeServer({ 'GET /api/audit': { body: [] }, 'GET /api/cases': { body: [] } })
    const u = userEvent.setup()
    renderApp(<AuditPage />)
    const csv = await screen.findByRole('link', { name: 'Exportar CSV' })
    expect(csv).toHaveAttribute('href', '/api/audit/export?format=csv')
    expect(csv).toHaveAttribute('download')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de actor' }), 'agent')
    expect(screen.getByRole('link', { name: 'Exportar JSON Lines' })).toHaveAttribute(
      'href',
      '/api/audit/export?format=jsonl&actor_kind=agent',
    )
  })
})
