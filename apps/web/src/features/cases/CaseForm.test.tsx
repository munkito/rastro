import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/lib/api'
import { renderApp } from '@/test/utils'
import { CaseForm } from './CaseForm'
import { emptyCase, todayISO, validateCase } from './schema'
import type { CaseFormValues } from './schema'

const valid: CaseFormValues = {
  ...emptyCase,
  name: 'Caso uno',
  purpose: 'Investigar un posible fraude',
  legal_basis: 'consent',
  retention_until: '2999-01-01',
}

describe('validateCase', () => {
  it('acepta un caso válido', () => expect(validateCase(valid)).toEqual({}))

  it('interés legítimo exige ponderación de al menos 50 caracteres', () => {
    const v = { ...valid, legal_basis: 'legitimate_interest' as const }
    expect(validateCase(v).balancing_text).toBeDefined()
    expect(validateCase({ ...v, balancing_text: 'x'.repeat(49) }).balancing_text).toBeDefined()
    expect(validateCase({ ...v, balancing_text: 'x'.repeat(50) }).balancing_text).toBeUndefined()
  })

  it('la retención es obligatoria y posterior a hoy', () => {
    expect(validateCase({ ...valid, retention_until: '' }).retention_until).toBeDefined()
    const today = todayISO()
    expect(validateCase({ ...valid, retention_until: today }, today).retention_until).toBeDefined()
    expect(validateCase({ ...valid, retention_until: '2000-01-01' }).retention_until).toBeDefined()
    expect(validateCase({ ...valid, retention_until: '2999-01-02' }).retention_until).toBeUndefined()
  })

  it('valida finalidad, nombre y etiquetas', () => {
    const e = validateCase({ ...valid, name: '', purpose: 'corta', tags: Array(21).fill('a').join(',') })
    expect(Object.keys(e).sort()).toEqual(['name', 'purpose', 'tags'])
  })
})

describe('CaseForm', () => {
  const setup = (error: unknown = null) => {
    const onSubmit = vi.fn()
    renderApp(<CaseForm initial={emptyCase} submitLabel="Crear caso" pending={false} error={error} onSubmit={onSubmit} onCancel={() => {}} />)
    return { onSubmit, u: userEvent.setup() }
  }

  it('la ponderación solo aparece con interés legítimo y bloquea el envío si falta', async () => {
    const { onSubmit, u } = setup()
    expect(screen.queryByLabelText(/Ponderación/)).not.toBeInTheDocument()
    await u.type(screen.getByLabelText(/^Nombre/), 'Caso uno')
    await u.type(screen.getByLabelText(/^Finalidad/), 'Investigar un posible fraude')
    await u.selectOptions(screen.getByLabelText(/Base jurídica/), 'legitimate_interest')
    expect(screen.getByLabelText(/Ponderación/)).toBeInTheDocument()
    await u.type(screen.getByLabelText(/Conservar hasta/), '2999-01-01')
    await u.click(screen.getByRole('button', { name: 'Crear caso' }))
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByText(/ponderación es obligatoria/)).toBeInTheDocument()

    await u.type(screen.getByLabelText(/Ponderación/), 'x'.repeat(50))
    await u.click(screen.getByRole('button', { name: 'Crear caso' }))
    expect(onSubmit).toHaveBeenCalledOnce()
    expect(onSubmit.mock.calls[0]![0]).toMatchObject({ legal_basis: 'legitimate_interest', retention_until: '2999-01-01' })
  })

  it('rechaza una retención pasada', async () => {
    const { onSubmit, u } = setup()
    await u.type(screen.getByLabelText(/^Nombre/), 'Caso uno')
    await u.type(screen.getByLabelText(/^Finalidad/), 'Investigar un posible fraude')
    await u.selectOptions(screen.getByLabelText(/Base jurídica/), 'consent')
    await u.type(screen.getByLabelText(/Conservar hasta/), '2000-01-01')
    await u.click(screen.getByRole('button', { name: 'Crear caso' }))
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByText(/posterior a hoy/)).toBeInTheDocument()
  })

  it('muestra los 422 del servidor junto al campo', () => {
    setup(new ApiError(422, 'validation', [{ field: 'purpose', message: 'mensaje del servidor' }]))
    expect(screen.getByText('mensaje del servidor')).toBeInTheDocument()
  })

  it('ofrece las 5 bases jurídicas traducidas', () => {
    setup()
    const opts = screen.getByLabelText(/Base jurídica/).querySelectorAll('option')
    expect(Array.from(opts).map((o) => o.textContent)).toEqual([
      'Elige una opción', 'Consentimiento', 'Obligación legal', 'Interés público', 'Interés legítimo', 'Seguridad interna',
    ])
  })
})
