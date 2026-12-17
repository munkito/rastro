import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { DETECT_TYPES } from '../paste/detectFixtures'
import { useGraphStore } from '../store'
import { FakeServer } from '../sync/fakeServer'
import { entity } from '../sync/testkit'
import { EntityList } from './EntityList'
import { filterRows, makeRow, sortRows } from './rows'

const st = () => useGraphStore.getState()

// jsdom no calcula tamaños: el contenedor mide 280 px de alto y 900 de ancho.
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, get: () => 280 })
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', { configurable: true, get: () => 900 })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 280 })
})

async function open(n: number) {
  const server = new FakeServer()
  server.seed(
    Array.from({ length: n }, (_, i) =>
      entity(`e${i}`, {
        value: `host-${i}.ejemplo.com`, weight: i % 101, bookmark: i % 5 === 0 ? 'red' : null, created_by: i % 2 ? 'ana' : 'luis',
        created_at: `2026-12-${String(1 + (i % 28)).padStart(2, '0')}T10:00:00Z`,
      }),
    ),
  )
  await st().open({ transport: server, types: DETECT_TYPES, icons: {}, readOnly: false })
}

describe('vista de lista (F1-15)', () => {
  afterEach(() => st().close())

  it('con 50.000 entidades solo se pintan las filas visibles y al desplazar cambian', async () => {
    await open(50_000)
    render(<EntityList focusOn={() => undefined} onClose={() => undefined} />)
    const grid = screen.getByRole('grid')
    expect(grid).toHaveAttribute('aria-rowcount', '50002')
    const rows = () => screen.getAllByRole('row').filter((r) => r.hasAttribute('aria-rowindex') && Number(r.getAttribute('aria-rowindex')) > 2)
    const first = rows()
    expect(first.length).toBeGreaterThan(5)
    expect(first.length).toBeLessThan(60)
    expect(screen.getByText('50.000 de 50.000')).toBeInTheDocument()
    grid.scrollTop = 28 * 30_000
    fireEvent.scroll(grid)
    await act(async () => undefined)
    const after = rows()
    expect(after.length).toBeLessThan(60)
    expect(after.some((r) => Number(r.getAttribute('aria-rowindex')) > 29_000)).toBe(true)
    expect(document.querySelectorAll('[role=row]').length).toBeLessThan(70)
  })

  it('un clic en una fila selecciona la entidad y centra el lienzo en ella', async () => {
    await open(200)
    const focusOn = vi.fn()
    render(<EntityList focusOn={focusOn} onClose={() => undefined} />)
    const u = userEvent.setup()
    await u.click(screen.getByText('host-3.ejemplo.com'))
    expect(st().selection).toEqual(['e3'])
    expect(focusOn).toHaveBeenCalledWith(['e3'])
  })

  it('con el teclado: flechas mueven la fila activa e Intro la selecciona', async () => {
    await open(200)
    const focusOn = vi.fn()
    render(<EntityList focusOn={focusOn} onClose={() => undefined} />)
    const u = userEvent.setup()
    screen.getByRole('grid').focus()
    await u.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    expect(st().selection).toEqual(['e2'])
    expect(focusOn).toHaveBeenLastCalledWith(['e2'])
  })

  it('el conmutador muestra solo la selección', async () => {
    await open(100)
    st().select(['e1', 'e2'])
    render(<EntityList focusOn={() => undefined} onClose={() => undefined} />)
    await userEvent.setup().click(screen.getByLabelText('Solo la selección'))
    expect(screen.getByText('2 de 2')).toBeInTheDocument()
  })

  it('ordena con la cabecera (aria-sort) y filtra por columna', async () => {
    await open(100)
    render(<EntityList focusOn={() => undefined} onClose={() => undefined} />)
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Peso' }))
    await u.click(screen.getByRole('button', { name: 'Peso' }))
    expect(screen.getByRole('columnheader', { name: 'Peso' })).toHaveAttribute('aria-sort', 'descending')
    await u.type(screen.getByLabelText('Filtrar Valor'), 'host-7')
    expect(screen.getByText('11 de 100')).toBeInTheDocument() // host-7 y host-70..79
    await u.selectOptions(screen.getByLabelText('Filtrar Marcador'), 'red')
    expect(screen.getByText('2 de 100')).toBeInTheDocument() // 70 y 75
  })
})

describe('filas: filtros y orden', () => {
  const rows = [
    entity('a', { value: 'b.com', weight: 5, bookmark: 'red', created_by: 'ana', created_at: '2026-01-02' }),
    entity('b', { value: 'A.com', weight: 50, bookmark: null, created_by: 'Luis', created_at: '2026-03-01' }),
    entity('c', { value: 'c10.com', weight: 50, bookmark: 'blue', created_by: 'ana', created_at: '2026-02-01' }),
    entity('d', { value: 'c9.com', weight: 1, bookmark: 'blue', created_by: 'ana', created_at: '2026-02-01' }),
  ].map((e) => makeRow(e, 'Dominio'))
  const ids = (r: typeof rows) => r.map((x) => x.id).join('')

  it('ordena texto sin distinguir mayúsculas y números de forma natural', () => {
    expect(ids(sortRows(rows, { col: 'value', dir: 'asc' }))).toBe('badc')
    expect(ids(sortRows(rows, { col: 'weight', dir: 'desc' }))).toBe('bcad')
    expect(ids(sortRows(rows, { col: 'bookmark', dir: 'asc' }))).toBe('bacd')
    expect(sortRows(rows, null)).toBe(rows)
  })

  it('filtra cada columna', () => {
    expect(ids(filterRows(rows, { value: 'C1' }))).toBe('c')
    expect(ids(filterRows(rows, { author: 'ana' }))).toBe('acd')
    expect(ids(filterRows(rows, { weight: '50' }))).toBe('bc')
    expect(ids(filterRows(rows, { bookmark: 'none' }))).toBe('b')
    expect(ids(filterRows(rows, { created: '2026-02' }))).toBe('cd')
    expect(ids(filterRows(rows, { type: 'domi', value: 'com', bookmark: 'blue' }))).toBe('cd')
    expect(filterRows(rows, {})).toBe(rows)
  })
})
