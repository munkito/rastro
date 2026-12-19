import { QueryClient } from '@tanstack/react-query'
import { screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '@/i18n'
import { renderApp } from '@/test/utils'
import { CATALOG } from './testCatalog'
import { SummaryView } from './SummaryView'
import type { ImportJob } from './types'

const job = (skipped: NonNullable<ImportJob['summary']['skipped']>): ImportJob =>
  ({
    id: 'j',
    graph_id: 'g',
    status: 'done',
    summary: { entities_created: 1, skipped_count: skipped.length, skipped },
  }) as unknown as ImportJob

function show(j: ImportJob) {
  const client = new QueryClient()
  client.setQueryData(['catalog'], CATALOG)
  renderApp(<SummaryView job={j} undoable />, '/', client)
}

describe('SummaryView: motivos de lo saltado', () => {
  afterEach(() => void i18n.changeLanguage('es'))

  it('un valor no válido dice qué tipo esperaba, en español', () => {
    show(job([{ row: 10, reason: 'x', code: 'invalid_value', type_id: 'rastro.IPv4Address', value: '999.999.1.1' }]))
    expect(screen.getByText('Fila 10: «999.999.1.1» no es válido como Dirección IPv4')).toBeInTheDocument()
  })

  it('y en inglés, con el nombre inglés del tipo', async () => {
    await i18n.changeLanguage('en')
    show(job([{ row: 10, reason: 'x', code: 'invalid_value', type_id: 'rastro.IPv4Address', value: '999.999.1.1' }]))
    expect(screen.getByText('Row 10: “999.999.1.1” is not a valid IPv4 address')).toBeInTheDocument()
  })

  it('sin código, el motivo del servidor; con un tipo que no está en el catálogo, se nombra por su id', () => {
    show(job([{ row: 3, reason: 'Referencia repetida' }, { row: 4, reason: 'otro', code: 'invalid_value', type_id: 'x.Nope', value: 'v' }]))
    expect(screen.getByText('Fila 3: Referencia repetida')).toBeInTheDocument()
    expect(screen.getByText('Fila 4: «v» no es válido como x.Nope')).toBeInTheDocument()
  })
})
