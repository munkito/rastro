import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import '@/i18n'
import { AdminNav } from './AdminNav'

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <AdminNav />
    </MemoryRouter>,
  )

describe('navegación de administración (F6b-2: la barra se cortaba a 1360 px)', () => {
  it('agrupa las cinco páginas tras un botón que se despliega y se cierra con Escape', async () => {
    renderAt('/cases')
    const btn = screen.getByRole('button', { name: 'Administración' })
    expect(btn).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('link', { name: 'Usuarios' })).toBeNull()
    await userEvent.click(btn)
    expect(btn).toHaveAttribute('aria-expanded', 'true')
    const names = screen.getAllByRole('link').map((a) => a.textContent)
    expect(names).toEqual(['Usuarios', 'Transforms', 'Extensiones', 'Conjuntos de datos', 'Automatización'])
    expect(screen.getByRole('link', { name: 'Conjuntos de datos' })).toHaveAttribute('href', '/admin/datasets')
    fireEvent.keyDown(screen.getByRole('link', { name: 'Usuarios' }), { key: 'Escape' })
    expect(btn).toHaveAttribute('aria-expanded', 'false')
    expect(btn).toHaveFocus()
  })

  it('se cierra al elegir una página y marca el botón como activo dentro de administración', async () => {
    renderAt('/admin/datasets')
    const btn = screen.getByRole('button', { name: 'Administración' })
    expect(btn.className).toContain('border-accent')
    await userEvent.click(btn)
    await userEvent.click(screen.getByRole('link', { name: 'Usuarios' }))
    expect(btn).toHaveAttribute('aria-expanded', 'false')
  })

  it('un clic fuera lo cierra', async () => {
    renderAt('/cases')
    const btn = screen.getByRole('button', { name: 'Administración' })
    await userEvent.click(btn)
    fireEvent.pointerDown(document.body)
    expect(btn).toHaveAttribute('aria-expanded', 'false')
  })

  it('se cierra cuando el foco sale del grupo o la barra se desplaza', async () => {
    renderAt('/cases')
    const btn = screen.getByRole('button', { name: 'Administración' })
    await userEvent.click(btn)
    fireEvent.focusOut(btn, { relatedTarget: document.body })
    expect(btn).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(btn)
    fireEvent.scroll(window)
    expect(btn).toHaveAttribute('aria-expanded', 'false')
  })

  it('elegir la página en la que ya estás también lo cierra', async () => {
    renderAt('/users')
    const btn = screen.getByRole('button', { name: 'Administración' })
    await userEvent.click(btn)
    await userEvent.click(screen.getByRole('link', { name: 'Usuarios' }))
    expect(btn).toHaveAttribute('aria-expanded', 'false')
  })
})
