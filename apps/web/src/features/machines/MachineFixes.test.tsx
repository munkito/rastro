import { useState } from 'react'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { EditorView } from '@codemirror/view'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { renderApp } from '@/test/utils'
import { CronField } from './CronField'
import { axeViolations, fakeServer, me } from './fakeServer'
import { MachineEditor } from './MachineEditor'
import { MachineMenuSection } from './MachineMenuSection'
import { MachinesPage } from './MachinesPage'
import { detail, summary } from './testkit'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  useGraphStore.setState({ engine: null })
})

describe('página de machines: vacío y error de carga', () => {
  it('sin machines, quien puede escribir ve la llamada a «Nueva machine» (y es el único botón primario)', async () => {
    fakeServer({ 'GET /api/machines': { body: [] }, 'GET /api/auth/me': { body: me('analyst') } })
    renderApp(<MachinesPage />, '/machines')
    expect(await screen.findByText('No hay machines todavía.')).toBeInTheDocument()
    const links = await screen.findAllByRole('link', { name: 'Nueva machine' })
    expect(links).toHaveLength(2)
    expect(links.every((l) => l.getAttribute('href') === '/machines/new')).toBe(true)
    expect(await axeViolations()).toEqual([])
  })

  it('sin permiso de escritura, el vacío no ofrece crear', async () => {
    fakeServer({ 'GET /api/machines': { body: [] }, 'GET /api/auth/me': { body: me('viewer') } })
    renderApp(<MachinesPage />, '/machines')
    expect(await screen.findByText('No hay machines todavía.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Nueva machine' })).toBeNull()
  })

  it('si la lista no carga, dice por qué y deja «Reintentar»', async () => {
    let fail = true
    const srv = fakeServer({ 'GET /api/machines': () => (fail ? { status: 500, body: { detail: 'x' } } : { body: [summary()] }) })
    renderApp(<MachinesPage />, '/machines')
    const retry = await screen.findByRole('button', { name: 'Reintentar' })
    fail = false
    await userEvent.setup().click(retry)
    expect(await screen.findByText('Huella de dominio')).toBeInTheDocument()
    expect(srv.sent('GET /api/machines').length).toBeGreaterThanOrEqual(2)
  })

  it('los filtros usan los campos con etiqueta del sistema de diseño', async () => {
    fakeServer({ 'GET /api/machines': { body: [summary()] } })
    renderApp(<MachinesPage />, '/machines')
    await screen.findByText('Huella de dominio')
    expect(screen.getByRole('searchbox', { name: 'Buscar por nombre' })).toHaveAttribute('id')
    expect(screen.getByRole('combobox', { name: 'Origen' }).className).toContain('border-line-strong')
  })

  it('una de paquete que no se puede borrar explica que es de solo lectura', async () => {
    fakeServer({
      'GET /api/machines': { body: [summary({ editable: true, source: 'custom', package: null })] },
      'DELETE /api/machines/core.domain_footprint': { status: 409, body: { detail: 'machine_readonly' } },
    })
    const u = userEvent.setup()
    renderApp(<MachinesPage />, '/machines')
    await u.click(await screen.findByRole('button', { name: 'Borrar Huella de dominio' }))
    await u.click(within(screen.getByRole('dialog')).getByRole('button', { name: /^Borrar/ }))
    expect(await screen.findByText(/Las machines de paquete son de solo lectura/)).toBeInTheDocument()
  })
})

describe('editor: «Guardar» y cambios sin guardar', () => {
  const valid = { valid: true, available: true, problems: [], confirm_steps: [], disclaimers: [] }
  const page = (route: string) =>
    renderApp(
      <Routes>
        <Route path="/machines/:ref" element={<MachineEditor />} />
      </Routes>,
      route,
    )

  it('«Guardar» está en la cabecera de la página, junto al encabezado, y es el único primario', async () => {
    fakeServer({ 'POST /api/machines/validate': { body: valid } })
    page('/machines/new')
    const save = await screen.findByRole('button', { name: 'Guardar' })
    const h1 = screen.getByRole('heading', { level: 1 })
    expect(h1.parentElement).toContainElement(save)
    expect(document.querySelectorAll('button.bg-accent')).toHaveLength(1)
  })

  it('con cambios sin guardar, cerrar la pestaña pide confirmación; sin cambios, no', async () => {
    fakeServer({ 'POST /api/machines/validate': { body: valid } })
    page('/machines/new')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    const clean = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(clean)
    expect(clean.defaultPrevented).toBe(false)
    const v = EditorView.findFromDOM(document.querySelector('.cm-editor') as HTMLElement)!
    act(() => v.dispatch({ changes: { from: 0, insert: '# ' } }))
    await waitFor(() => {
      const dirty = new Event('beforeunload', { cancelable: true })
      window.dispatchEvent(dirty)
      expect(dirty.defaultPrevented).toBe(true)
    })
  })
})

describe('menú de machines: una no disponible', () => {
  it('atenúa solo el nombre y los chips: el motivo se queda con su contraste', async () => {
    useGraphStore.setState({ types: { 'rastro.Domain': { ancestors: [] } } as never, engine: { model: { entities: new Map([['d1', { type_id: 'rastro.Domain' }]]) } } as never })
    fakeServer({ 'GET /api/machines': { body: [summary({ available: false })] } })
    renderApp(<MachineMenuSection ids={['d1']} query="" />)
    const item = await screen.findByRole('menuitem')
    expect(item.className).toContain('group')
    expect(item.className).not.toContain('aria-disabled:opacity-50')
    expect(within(item).getByText('Huella de dominio').className).toContain('group-aria-disabled:opacity-50')
    const reason = within(item).getByText(/No disponible/)
    expect(reason.className).toContain('text-ink-2')
    expect(reason.className).not.toContain('opacity')
    expect(reason.closest('[class*="opacity"]')).toBeNull()
  })
})

describe('campo de cron: la región viva no repite cada pulsación', () => {
  function Harness() {
    const [cron, setCron] = useState('0 7 * * 1')
    return <CronField cron={cron} tz="Europe/Madrid" onCron={setCron} onTz={() => {}} />
  }
  const live = () => document.querySelector('[aria-live="polite"].sr-only') as HTMLElement

  it('anuncia al dejar de teclear (≈ 800 ms) y no antes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date('2026-12-21T10:00:00Z') })
    const u = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<Harness />)
    expect(live().textContent).toContain('Cada lunes a las 07:00')
    const input = screen.getByRole('textbox', { name: 'Cuándo' })
    await u.clear(input)
    await u.type(input, '0 8 * * 2')
    // el texto visible ya cambió, pero la región viva todavía no ha dicho nada nuevo
    expect(screen.getByText('Cada martes a las 08:00')).toBeInTheDocument()
    expect(live().textContent).not.toContain('martes')
    await act(() => vi.advanceTimersByTimeAsync(900))
    expect(live().textContent).toContain('Cada martes a las 08:00')
  })

  it('al salir del campo anuncia de inmediato', async () => {
    const u = userEvent.setup()
    render(<Harness />)
    const input = screen.getByRole('textbox', { name: 'Cuándo' })
    await u.clear(input)
    await u.type(input, '0 9 * * 3')
    expect(live().textContent).not.toContain('miércoles')
    await u.tab()
    expect(live().textContent).toContain('Cada miércoles a las 09:00')
  })
})

describe('plantilla de detalle de machine de paquete', () => {
  it('una de paquete abierta de solo lectura sigue sin botón «Guardar»', async () => {
    fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    renderApp(
      <Routes>
        <Route path="/machines/:ref" element={<MachineEditor />} />
      </Routes>,
      '/machines/core.domain_footprint',
    )
    expect(await screen.findByText(/es de solo lectura/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Guardar' })).toBeNull()
  })
})
