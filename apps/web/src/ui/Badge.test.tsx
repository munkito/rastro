import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Badge } from './Badge'

describe('Badge', () => {
  it('el texto del chip no se parte en dos líneas ni se encoge en una celda estrecha', () => {
    render(<Badge>Sin clave</Badge>)
    const chip = screen.getByText('Sin clave')
    expect(chip.className).toMatch(/whitespace-nowrap/)
    expect(chip.className).toMatch(/shrink-0/)
  })
})
