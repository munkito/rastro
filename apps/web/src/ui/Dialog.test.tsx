import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { Dialog } from './Dialog'

function Demo() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>abrir</button>
      <Dialog open={open} title="Título" onClose={() => setOpen(false)}>
        <button>dentro</button>
      </Dialog>
    </>
  )
}

describe('Dialog', () => {
  it('deja inerte #root y sin scroll mientras está abierto, y lo restaura', async () => {
    const root = document.createElement('div')
    root.id = 'root'
    document.body.appendChild(root)
    render(<Demo />, { container: root })
    const u = userEvent.setup()
    await u.click(screen.getByText('abrir'))
    expect(root).toHaveAttribute('inert')
    expect(document.body.style.overflow).toBe('hidden')
    expect(screen.getByText('dentro')).toHaveFocus()
    await u.keyboard('{Escape}')
    expect(root).not.toHaveAttribute('inert')
    expect(document.body.style.overflow).toBe('')
    expect(screen.getByText('abrir')).toHaveFocus()
    root.remove()
  })
})
