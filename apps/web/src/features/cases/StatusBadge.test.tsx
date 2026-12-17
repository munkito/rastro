import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusBadge } from './StatusBadge'

describe('StatusBadge', () => {
  it.each([
    ['open', 'Abierto', 'var(--ok)'],
    ['closed', 'Cerrado', 'var(--warn)'],
    ['archived', 'Archivado', 'var(--ink-2)'],
  ] as const)('%s lleva su color y su texto', (status, text, color) => {
    render(<StatusBadge status={status} />)
    const dot = screen.getByText(text).querySelector('span')!
    expect(dot.style.background).toBe(color)
  })
})
