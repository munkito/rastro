import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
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
})
