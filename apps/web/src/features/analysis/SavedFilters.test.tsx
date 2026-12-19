import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as prefs from '../viewlets/prefs'
import { FilterDialog } from './FilterDialog'
import { newCond } from './filterDraft'
import { usePanels } from './panels'
import { useSavedFilters } from './savedFilters'

afterEach(() => {
  useSavedFilters.setState({ graphId: null, list: [] })
  usePanels.setState({ filter: false })
  vi.restoreAllMocks()
})

describe('filtros guardados en el diálogo', () => {
  it('guardar con nombre, elegirlo para rellenar el diálogo y borrarlo', async () => {
    const u = userEvent.setup()
    const save = vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    useSavedFilters.setState({
      graphId: 'g1',
      list: [{ name: 'Con «riesgo»', draft: { mode: 'or', conds: [{ ...newCond('prop'), name: 'riesgo', op: 'gt', value: '5' }] } }],
    })
    usePanels.setState({ filter: true })
    render(<FilterDialog />)
    expect(screen.getByLabelText('Cumplir')).toHaveValue('and')
    await u.selectOptions(screen.getByLabelText('Filtro guardado'), 'Con «riesgo»')
    expect(screen.getByLabelText('Cumplir')).toHaveValue('or')
    expect(screen.getByLabelText('Valor (condición 1)')).toHaveValue('5')
    await u.type(screen.getByLabelText('Guardar estas condiciones como'), 'Copia{Enter}')
    // Intro en el nombre guarda, no aplica el filtro
    expect(usePanels.getState().filter).toBe(true)
    // dos regiones de estado: la de guardar y la de «Deshacer» un borrado
    expect(screen.getByText(/^Guardado «Copia»/)).toHaveAttribute('role', 'status')
    expect(save).toHaveBeenLastCalledWith('g1', {
      filters: [expect.objectContaining({ name: 'Con «riesgo»' }), expect.objectContaining({ name: 'Copia' })],
    })
    await u.click(screen.getByRole('button', { name: 'Borrar el filtro «Con «riesgo»»' }))
    expect(useSavedFilters.getState().list.map((f) => f.name)).toEqual(['Copia'])
    // borrar no pregunta: deja «Deshacer» con el foco, y deshacer lo devuelve a su sitio y al selector
    const undo = screen.getByRole('button', { name: 'Deshacer' })
    expect(undo).toHaveFocus()
    expect(screen.getByText('Filtro «Con «riesgo»» borrado.')).toBeInTheDocument()
    await u.click(undo)
    expect(useSavedFilters.getState().list.map((f) => f.name)).toEqual(['Con «riesgo»', 'Copia'])
    expect(screen.getByLabelText('Filtro guardado')).toHaveValue('Con «riesgo»')
    expect(screen.queryByRole('button', { name: 'Deshacer' })).toBeNull()
  })

  it('guardar con un nombre que ya existe lo dice: «Sustituido»', async () => {
    const u = userEvent.setup()
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    useSavedFilters.setState({ graphId: 'g1', list: [{ name: 'IPs', draft: { mode: 'and', conds: [] } }] })
    usePanels.setState({ filter: true })
    render(<FilterDialog />)
    await u.type(screen.getByLabelText('Guardar estas condiciones como'), 'IPs{Enter}')
    expect(screen.getByText('Sustituido «IPs» por estas condiciones.')).toBeInTheDocument()
  })
})
