import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Switch } from './Switch'

describe('Switch con showState', () => {
  it('el texto de estado tiene el mismo ancho mínimo encendido y apagado (pistas alineadas entre filas)', () => {
    const { rerender } = render(<Switch label="geo" checked onChange={() => {}} hideLabel showState />)
    const on = screen.getByText(/./, { selector: 'span[aria-hidden].text-13' }).className
    rerender(<Switch label="geo" checked={false} onChange={() => {}} hideLabel showState />)
    const off = screen.getByText(/./, { selector: 'span[aria-hidden].text-13' }).className
    expect(on).toMatch(/min-w-\[7rem\]/)
    expect(off).toBe(on)
  })
})
