import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Tabs } from './Tabs'

function Demo() {
  const [v, setV] = useState<'a' | 'b' | 'c'>('a')
  return (
    <Tabs
      label="Secciones"
      value={v}
      onChange={setV}
      tabs={[
        { id: 'a', label: 'Uno' },
        { id: 'b', label: 'Dos' },
        { id: 'c', label: 'Tres' },
      ]}
    >
      <p>contenido {v}</p>
    </Tabs>
  )
}

describe('Tabs', () => {
  it('expone tablist, tab seleccionado y panel enlazado', () => {
    render(<Demo />)
    expect(screen.getByRole('tablist', { name: 'Secciones' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Uno', selected: true })).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('tab', { name: 'Dos' })).toHaveAttribute('tabindex', '-1')
    expect(screen.getByRole('tabpanel', { name: 'Uno' })).toHaveTextContent('contenido a')
  })
  it('flechas, Inicio y Fin cambian de pestaña y mueven el foco', async () => {
    const u = userEvent.setup()
    render(<Demo />)
    await u.tab()
    await u.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Dos' })).toHaveFocus()
    expect(screen.getByRole('tabpanel')).toHaveTextContent('contenido b')
    await u.keyboard('{End}')
    expect(screen.getByRole('tab', { name: 'Tres', selected: true })).toHaveFocus()
    await u.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Uno' })).toHaveFocus()
    await u.keyboard('{ArrowLeft}')
    expect(screen.getByRole('tab', { name: 'Tres' })).toHaveFocus()
    await u.keyboard('{Home}')
    expect(screen.getByRole('tab', { name: 'Uno', selected: true })).toHaveFocus()
  })
  it('un clic selecciona', async () => {
    render(<Demo />)
    await userEvent.setup().click(screen.getByRole('tab', { name: 'Dos' }))
    expect(screen.getByRole('tabpanel')).toHaveTextContent('contenido b')
  })
})
