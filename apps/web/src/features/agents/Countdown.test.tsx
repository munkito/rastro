import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import '@/i18n'
import { Countdown } from './Countdown'

const at = (s: number) => new Date(Date.now() + s * 1000).toISOString()

describe('Countdown', () => {
  it('con announce, avisa solo en el último minuto y no cada segundo', () => {
    const { rerender } = render(<Countdown expiresAt={at(300)} announce />)
    expect(screen.getByRole('status')).toHaveTextContent('')
    expect(screen.getByRole('timer')).toHaveAttribute('aria-live', 'off')
    rerender(<Countdown expiresAt={at(30)} announce />)
    expect(screen.getByRole('status')).toHaveTextContent('Caduca en menos de un minuto')
  })
  it('sin announce no hay región viva', () => {
    render(<Countdown expiresAt={at(30)} />)
    expect(screen.queryByRole('status')).toBeNull()
  })
})
