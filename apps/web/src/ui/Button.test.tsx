import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { Button } from './Button'

describe('Button', () => {
  it('con aria-disabled se ve desactivado (gris, sin hover) pero sigue enfocable', () => {
    render(<Button variant="primary" aria-disabled>Guardar</Button>)
    const b = screen.getByRole('button', { name: 'Guardar' })
    expect(b).not.toBeDisabled()
    expect(b.className).toMatch(/aria-disabled:opacity-50/)
    expect(b.className).toMatch(/aria-disabled:cursor-not-allowed/)
    expect(b.className).toMatch(/aria-disabled:hover:brightness-100/)
  })

  it.each([
    ['secondary', /aria-disabled:hover:bg-panel\b/],
    ['ghost', /aria-disabled:hover:bg-transparent/],
  ] as const)('con aria-disabled, %s no cambia de fondo al pasar el ratón', (variant, rule) => {
    render(<Button variant={variant} aria-disabled>Probar</Button>)
    expect(screen.getByRole('button', { name: 'Probar' }).className).toMatch(rule)
  })

  it('con aria-disabled, el clic no lanza la acción; sin él, sí', () => {
    const onClick = vi.fn()
    const { rerender } = render(<Button aria-disabled onClick={onClick}>Guardar</Button>)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(onClick).not.toHaveBeenCalled()
    rerender(<Button onClick={onClick}>Guardar</Button>)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(onClick).toHaveBeenCalledTimes(1)
  })
})
