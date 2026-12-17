import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Palette, DRAG_MIME } from './Palette'
import { TYPES } from './testTypes'

describe('Palette (F1-05)', () => {
  it('agrupa por categoría y muestra el valor de ejemplo en mono', () => {
    render(<Palette types={TYPES} disabled={false} onCreate={() => {}} />)
    expect(screen.getByRole('group', { name: 'Infraestructura' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Personal' })).toBeInTheDocument()
    expect(screen.getByText('192.0.2.1')).toHaveClass('font-mono')
  })

  it('filtra con el buscador y avisa si no hay coincidencias', async () => {
    render(<Palette types={TYPES} disabled={false} onCreate={() => {}} />)
    const u = userEvent.setup()
    await u.type(screen.getByRole('searchbox'), 'persona')
    expect(screen.queryByText('Dominio')).not.toBeInTheDocument()
    expect(screen.getByText('Persona')).toBeInTheDocument()
    await u.clear(screen.getByRole('searchbox'))
    await u.type(screen.getByRole('searchbox'), 'zzz')
    expect(screen.getByText('Ningún tipo coincide con la búsqueda.')).toBeInTheDocument()
  })

  it('Intro sobre un tipo lo crea en el centro y el doble clic también', async () => {
    const onCreate = vi.fn()
    render(<Palette types={TYPES} disabled={false} onCreate={onCreate} />)
    const u = userEvent.setup()
    const item = screen.getByRole('button', { name: /Dominio/ })
    item.focus()
    await u.keyboard('{Enter}')
    expect(onCreate).toHaveBeenCalledWith('rastro.Domain')
    await u.dblClick(screen.getByRole('button', { name: /Persona/ }))
    expect(onCreate).toHaveBeenCalledWith('rastro.Person')
  })

  it('arrastrar un tipo lleva su id en el DataTransfer', () => {
    render(<Palette types={TYPES} disabled={false} onCreate={() => {}} />)
    const data: Record<string, string> = {}
    fireEvent.dragStart(screen.getByRole('button', { name: /Dominio/ }), {
      dataTransfer: { setData: (k: string, v: string) => (data[k] = v), effectAllowed: '' },
    })
    expect(data[DRAG_MIME]).toBe('rastro.Domain')
  })

  it('en solo lectura no se puede arrastrar ni crear', () => {
    render(<Palette types={TYPES} disabled onCreate={() => {}} />)
    expect(screen.getByRole('button', { name: /Dominio/ })).toBeDisabled()
  })

  it('tabindex itinerante: un solo tab stop y las flechas mueven el foco entre tipos', async () => {
    render(<Palette types={TYPES} disabled={false} onCreate={() => {}} />)
    const items = screen.getAllByRole('button').filter((b) => b.hasAttribute('data-pal'))
    expect(items.filter((b) => b.tabIndex === 0)).toHaveLength(1)
    const u = userEvent.setup()
    items[0]!.focus()
    await u.keyboard('{ArrowDown}')
    expect(document.activeElement).toBe(items[1])
    expect(items.filter((b) => b.tabIndex === 0)).toEqual([items[1]])
    await u.keyboard('{End}')
    expect(document.activeElement).toBe(items[items.length - 1])
    await u.keyboard('{ArrowDown}')
    expect(document.activeElement).toBe(items[items.length - 1])
    await u.keyboard('{Home}')
    expect(document.activeElement).toBe(items[0])
    await u.keyboard('{ArrowUp}')
    expect(document.activeElement).toBe(items[0])
  })

  it('con onClose muestra el botón de cerrar la hoja', async () => {
    const onClose = vi.fn()
    render(<Palette types={TYPES} disabled={false} onCreate={() => {}} onClose={onClose} />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Cerrar la paleta' }))
    expect(onClose).toHaveBeenCalled()
  })
})
