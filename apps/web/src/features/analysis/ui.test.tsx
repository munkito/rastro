import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import type { Link } from '../graph/sync/types'
import { TYPES } from '../graph/testTypes'
import { AnalysisMenu, LayoutMenu } from './AnalysisMenu'
import { AnalysisStatus } from './AnalysisStatus'
import { FilterDialog } from './FilterDialog'
import { HopsDialog } from './HopsDialog'
import { usePanels } from './panels'
import { SearchBar } from './SearchBar'
import { useViewStore } from './viewStore'

const L = (id: string, s: string, t: string): Link => ({ id, source_id: s, target_id: t, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 })
const st = () => useGraphStore.getState()
const chips = () => within(screen.getByRole('group', { name: 'Estado del análisis' }))

beforeEach(async () => {
  useViewStore.getState().reset()
  usePanels.setState({ search: false, filter: false, hops: false, note: null, direction: 'DOWN' })
  const server = new FakeServer()
  server.seed(
    [entity('a', { value: 'alpha.com' }), entity('b', { value: 'beta.com' }), entity('c', { value: 'Café.com' }), entity('d', { type_id: 'rastro.IPv4Address', value: '192.0.2.1' })],
    [L('ab', 'a', 'b'), L('bc', 'b', 'c')],
  )
  await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
})
afterEach(() => st().close())

describe('menú «Analizar»', () => {
  it('se abre, se recorre con flechas, Escape devuelve el foco y lo que necesita selección está desactivado', async () => {
    const u = userEvent.setup()
    render(<AnalysisMenu onFocusSelection={() => {}} />)
    const btn = screen.getByRole('button', { name: 'Analizar' })
    await u.click(btn)
    const menu = screen.getByRole('menu', { name: 'Analizar' })
    const hijos = within(menu).getByRole('menuitem', { name: 'Hijos' })
    expect(hijos).toHaveAttribute('aria-disabled', 'true')
    expect(hijos).toHaveAccessibleDescription('Selecciona al menos una entidad')
    expect(within(menu).getByRole('menuitem', { name: 'Camino más corto entre las 2 seleccionadas' })).toHaveAccessibleDescription('Selecciona 2 entidades (hay 0)')
    // las no disponibles se pueden enfocar (dicen por qué) y no hacen nada
    expect(document.activeElement).toBe(within(menu).getByRole('menuitem', { name: 'Padres' }))
    await u.click(hijos)
    expect(screen.getByRole('menu')).toBeInTheDocument()
    await u.keyboard('{End}')
    expect(document.activeElement).toBe(within(menu).getByRole('menuitem', { name: /Filtrar/ }))
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    expect(document.activeElement).toBe(btn)
  })
  it('el camino entre dos seleccionadas se resalta y se avisa', async () => {
    const u = userEvent.setup()
    act(() => st().select(['a', 'c']))
    render(
      <>
        <AnalysisMenu onFocusSelection={() => {}} />
        <AnalysisStatus />
      </>,
    )
    await u.click(screen.getByRole('button', { name: 'Analizar' }))
    await u.click(screen.getByRole('menuitem', { name: 'Camino más corto entre las 2 seleccionadas' }))
    expect(useViewStore.getState().marked?.links).toEqual(['ab', 'bc'])
    // un solo aviso para el camino: el de lo resaltado, con los saltos (sin repetirlo en otro)
    expect(chips().getByText('Camino de 2 saltos resaltado')).toBeInTheDocument()
    expect(chips().queryByText(/Camino de 2 saltos resaltado\./)).toBeNull()
    expect(chips().queryByText('Camino resaltado')).toBeNull()
    // los saltos, como texto y en orden, sin depender de las etiquetas del lienzo
    await u.click(chips().getByRole('button', { name: 'Ver los saltos' }))
    const hops = chips().getByRole('list', { name: 'Saltos del camino' })
    expect(within(hops).getAllByRole('listitem').map((li) => li.textContent?.replace(/^\d+\./, ''))).toEqual(['alpha.com', 'beta.com', 'Café.com'])
    expect(chips().getByRole('button', { name: 'Ocultar los saltos' })).toHaveAttribute('aria-expanded', 'true')
    act(() => st().select(['a', 'd']))
    await u.click(screen.getByRole('button', { name: 'Analizar' }))
    await u.click(screen.getByRole('menuitem', { name: 'Camino más corto entre las 2 seleccionadas' }))
    expect(chips().getByText('No hay camino entre esas dos entidades.')).toBeInTheDocument()
  })
  it('ocultar y mostrar todo desde el menú y desde el aviso', async () => {
    const u = userEvent.setup()
    act(() => st().select(['a']))
    render(
      <>
        <AnalysisMenu onFocusSelection={() => {}} />
        <AnalysisStatus />
      </>,
    )
    await u.click(screen.getByRole('button', { name: 'Analizar' }))
    await u.click(screen.getByRole('menuitem', { name: 'Ocultar la selección' }))
    expect(chips().getByText('1 entidad oculta')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'Mostrar todo' }))
    expect(useViewStore.getState().hidden.size).toBe(0)
  })
})

describe('menú «Distribuir»', () => {
  it('dice sobre qué actúa, marca la dirección elegida y se desactiva en solo lectura', async () => {
    const u = userEvent.setup()
    act(() => st().select(['a', 'b']))
    const { rerender } = render(<LayoutMenu />)
    await u.click(screen.getByRole('button', { name: 'Distribuir' }))
    expect(screen.getByText('La selección (2)')).toBeInTheDocument()
    await u.click(screen.getByRole('menuitemradio', { name: 'Hacia la derecha' }))
    expect(usePanels.getState().direction).toBe('RIGHT')
    expect(screen.getByRole('menuitemradio', { name: 'Hacia la derecha' })).toHaveAttribute('aria-checked', 'true')
    act(() => useGraphStore.setState({ readOnly: true }))
    rerender(<LayoutMenu />)
    expect(screen.getByRole('button', { name: 'Distribuir' })).toBeDisabled()
  })
})

describe('búsqueda en el grafo', () => {
  it('cuenta sin acentos, va a la siguiente con Intro y Escape cierra y quita la marca', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const go = vi.fn()
    usePanels.setState({ search: true })
    render(<SearchBar go={go} />)
    await u.type(screen.getByRole('searchbox', { name: 'Buscar en el grafo' }), 'cafe')
    await act(() => vi.advanceTimersByTimeAsync(200))
    expect(screen.getByRole('status')).toHaveTextContent('1 coincidencia')
    await u.keyboard('{Enter}')
    expect(go).toHaveBeenCalledWith('c')
    expect(st().selection).toEqual(['c'])
    expect(screen.getByRole('status')).toHaveTextContent('1 de 1')
    await u.keyboard('{Escape}')
    expect(usePanels.getState().search).toBe(false)
    expect(useViewStore.getState().marked).toBeNull()
    vi.useRealTimers()
  })
  it('Intro justo después de escribir va a lo nuevo, no a la búsqueda anterior', async () => {
    const u = userEvent.setup()
    const go = vi.fn()
    usePanels.setState({ search: true })
    render(<SearchBar go={go} />)
    const box = screen.getByRole('searchbox', { name: 'Buscar en el grafo' })
    await u.type(box, 'cafe')
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('1 coincidencia'))
    await u.clear(box)
    await u.type(box, '192.0{Enter}')
    expect(go).toHaveBeenLastCalledWith('d')
  })
})

describe('filtros y saltos', () => {
  it('una regex inválida se explica en su condición y no se aplica', async () => {
    const u = userEvent.setup()
    usePanels.setState({ filter: true })
    render(<FilterDialog />)
    await u.selectOptions(screen.getByLabelText('Condición 1'), 'prop')
    await u.selectOptions(screen.getByLabelText('Comparación (condición 1)'), 'regex')
    await u.type(screen.getByLabelText('Valor (condición 1)'), '[[')
    await u.click(screen.getByRole('button', { name: 'Resaltar' }))
    expect(screen.getByText('La expresión regular no es válida.')).toBeInTheDocument()
    expect(useViewStore.getState().marked).toBeNull()
    await u.clear(screen.getByLabelText('Valor (condición 1)'))
    await u.type(screen.getByLabelText('Valor (condición 1)'), '^b')
    await u.click(screen.getByRole('button', { name: 'Seleccionar' }))
    expect(st().selection).toEqual(['b'])
    expect(usePanels.getState().filter).toBe(false)
  })
  it('vecinos a N saltos solo acepta enteros de 1 a 10', async () => {
    const u = userEvent.setup()
    act(() => st().select(['a']))
    usePanels.setState({ hops: true })
    render(<HopsDialog />)
    const input = screen.getByLabelText('Saltos (de 1 a 10)')
    await u.clear(input)
    await u.type(input, '11')
    expect(screen.getByRole('button', { name: 'Seleccionar' })).toBeDisabled()
    expect(screen.getByText('Escribe un número entero de 1 a 10.')).toBeInTheDocument()
    await u.clear(input)
    await u.type(input, '2')
    await u.click(screen.getByRole('button', { name: 'Seleccionar' }))
    expect([...st().selection].sort()).toEqual(['b', 'c'])
  })
})
