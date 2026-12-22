import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderApp, user } from '@/test/utils'
import type { Case, CaseRole, GlobalRole } from '@/lib/types'
import { GraphPage } from './GraphPage'
import { useGraphStore } from './store'
import { FakeServer } from './sync/fakeServer'
import { entity } from './sync/testkit'
import { TYPES } from './testTypes'

const focused: string[][] = []

// sigma necesita WebGL: aquí el lienzo es un doble que solo ofrece la API que usa la página.
vi.mock('./Canvas', () => ({
  Canvas: ({ apiRef }: { apiRef: { current: unknown } }) => {
    apiRef.current = { center: () => ({ x: 7, y: 8 }), focus: (ids: string[]) => focused.push(ids), zoomIn() {}, zoomOut() {}, fit() {}, fromClient: () => ({ x: 0, y: 0 }) }
    return <div data-testid="canvas" />
  },
}))

// tampoco hay WebGL para adelantar sigma mientras llega el estado
const warm = vi.hoisted(() => ({ prewarm: vi.fn(), release: vi.fn() }))
vi.mock('./sigmaConfig', () => ({ prewarmSigma: warm.prewarm, releasePrewarmedSigma: warm.release }))

const theCase = (my_role: CaseRole): Case => ({
  id: 'c1', name: 'Caso', description: null, purpose: 'x', legal_basis: 'consent', balancing_text: null,
  review_date: null, retention_until: '2999-01-01', status: 'open', tags: [], created_by: 'u1', created_at: '', my_role, agent_access: false,
})

function backend(role: GlobalRole, myRole: CaseRole) {
  const server = new FakeServer()
  server.seed([entity('a', { x: 3, y: 4 })])
  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  const f = vi.fn(async (input: string | URL | Request, init: RequestInit = {}) => {
    const [url = ''] = String(input).split('?')
    if (url === '/api/auth/me') return json(user(role))
    if (url === '/api/cases/c1') return json(theCase(myRole))
    if (url === '/api/cases/c1/graphs') return json([{ id: 'g1', case_id: 'c1', name: 'Mi grafo', version: 0, created_at: '' }])
    if (url === '/api/catalog/entity-types') return json({ version: 'v1', types: TYPES })
    if (url.startsWith('/api/catalog/icons/')) return new Response('<svg stroke="currentColor"></svg>')
    if (url === '/api/graphs/g1/state') {
      // el cliente pide el estado en filas (docs/api/F1.md §2)
      if (!String(input).includes('format=columns')) return json({ detail: 'formato' }, 422)
      const s = await server.getState()
      const ef = Object.keys(s.entities[0] ?? { id: '' })
      const lf = Object.keys(s.links[0] ?? { id: '' })
      return json({
        version: s.version, format: 'columns',
        entity_fields: ef, entities: s.entities.map((e) => ef.map((k) => (e as unknown as Record<string, unknown>)[k])),
        link_fields: lf, links: s.links.map((l) => lf.map((k) => (l as unknown as Record<string, unknown>)[k])),
      })
    }
    if (url === '/api/graphs/g1/ops' && init.method === 'POST') {
      const body = JSON.parse(String(init.body)) as { base_version: number; ops: never[] }
      const r = await server.postOps(body.base_version, body.ops)
      return r.kind === 'ok' ? json({ version: r.version, results: r.results }) : json({ detail: 'x' }, 500)
    }
    return json([])
  })
  vi.stubGlobal('fetch', f)
  return { f, server }
}

const page = () =>
  renderApp(
    <Routes>
      <Route path="/cases/:caseId/graphs/:graphId" element={<GraphPage />} />
    </Routes>,
    '/cases/c1/graphs/g1',
  )

describe('GraphPage', () => {
  afterEach(() => {
    useGraphStore.getState().close()
    localStorage.clear()
  })

  it('muestra paleta, lienzo, barra y panel de detalle', async () => {
    backend('analyst', 'editor')
    page()
    expect(await screen.findByTestId('canvas')).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Paleta de entidades' })).toBeInTheDocument()
    expect(screen.getByRole('toolbar', { name: 'Herramientas del grafo' })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Detalle' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Mi grafo' })).toBeInTheDocument()
    expect(screen.getByText('1 entidad, 0 enlaces')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Deshacer' })).toBeDisabled()
  })

  it('pide el estado en filas sin esperar al caso y adelanta sigma mientras llega', async () => {
    const { f } = backend('analyst', 'editor')
    warm.prewarm.mockClear()
    warm.release.mockClear()
    const { unmount } = page()
    const urls = () => f.mock.calls.map(([u]) => String(u))
    // al montar, antes de que respondan el caso y el catálogo, ya se ha pedido el estado
    expect(urls()).toContain('/api/graphs/g1/state?format=columns')
    expect(warm.prewarm).not.toHaveBeenCalled()
    await screen.findByTestId('canvas')
    expect(urls().filter((u) => u.startsWith('/api/graphs/g1/state'))).toHaveLength(1)
    expect(warm.prewarm).toHaveBeenCalledTimes(1)
    unmount()
    expect(warm.release).toHaveBeenCalled()
  })

  it('Intro sobre un tipo crea la entidad en el centro, la selecciona y la muestra en el detalle', async () => {
    const { server } = backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    screen.getByRole('button', { name: /Dominio/ }).focus()
    await u.keyboard('{Enter}')
    const s = useGraphStore.getState()
    const [id] = s.selection
    expect(id).toBeTruthy()
    const e = s.engine!.model.entities.get(id!)!
    expect(e.value).toBe('ejemplo.com')
    expect(Math.abs(e.x - 7)).toBeLessThanOrEqual(30)
    await waitFor(() => expect(screen.getByLabelText('Valor')).toHaveValue('ejemplo.com'))
    expect(screen.getByLabelText('Valor')).toHaveClass('font-mono')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Deshacer' })).toBeEnabled())
    expect(server.entities.size).toBe(2)
    expect(useGraphStore.getState().selection).toEqual([[...server.entities.keys()][1]])
  })

  it('con rol de lector todo queda en solo lectura', async () => {
    backend('analyst', 'viewer')
    page()
    await screen.findByTestId('canvas')
    expect(screen.getByRole('button', { name: /Dominio/ })).toBeDisabled()
    expect(screen.getAllByText(/Solo lectura/).length).toBeGreaterThan(0)
  })

  it('? abre la ayuda de atajos, con Escape se cierra', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    await u.keyboard('?')
    expect(screen.getByRole('dialog', { name: 'Atajos de teclado' })).toBeInTheDocument()
    expect(screen.getByText('Seleccionar todo')).toBeInTheDocument()
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('Ctrl+A selecciona todo, F centra y L abre la lista; dentro de un campo no actúan', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    await u.keyboard('{Control>}a{/Control}')
    expect(useGraphStore.getState().selection).toEqual(['a'])
    await u.keyboard('f')
    expect(focused.at(-1)).toEqual(['a'])
    expect(screen.queryByRole('region', { name: 'Lista de entidades' })).toBeNull()
    await u.keyboard('l')
    expect(screen.getByRole('region', { name: 'Lista de entidades' })).toBeInTheDocument()
    await u.type(screen.getByLabelText('Filtrar Valor'), 'l?d')
    expect(screen.queryByRole('dialog')).toBeNull()
    await u.keyboard('{Escape}')
  })

  it('Ctrl+V pega entidades con su tipo; el botón abre el diálogo con vista previa', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    fireEvent.paste(document.body, { clipboardData: { getData: () => 'ejemplo.org\n192.0.2.9' } })
    const m = useGraphStore.getState().engine!.model
    expect([...m.entities.values()].filter((e) => e.provisional || e.id !== 'a').map((e) => e.value).sort()).toEqual(['192.0.2.9', 'ejemplo.org'])
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Pegar entidades' }))
    await u.type(screen.getByRole('textbox', { name: 'Texto con las entidades' }), '192.0.2.7')
    expect(await screen.findByText('1 entidad detectada')).toBeInTheDocument()
  })

  it('Ctrl+V en solo lectura no crea nada', async () => {
    backend('analyst', 'viewer')
    page()
    await screen.findByTestId('canvas')
    fireEvent.paste(document.body, { clipboardData: { getData: () => 'ejemplo.org' } })
    expect(useGraphStore.getState().entityCount).toBe(1)
  })

  it('los atajos de una tecla se pueden desactivar en la ayuda y el ajuste se guarda; los de Ctrl siguen', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    await u.keyboard('?')
    const box = screen.getByRole('checkbox', { name: /Atajos de una sola tecla/ })
    expect(box).toBeChecked()
    await u.click(box)
    expect(localStorage.getItem('rastro.shortcuts.single')).toBe('off')
    await u.keyboard('{Escape}')
    await u.keyboard('l')
    expect(screen.queryByRole('region', { name: 'Lista de entidades' })).toBeNull()
    await u.keyboard('{Control>}a{/Control}')
    expect(useGraphStore.getState().selection).toEqual(['a'])
    await u.keyboard('?')
    await u.click(screen.getByRole('checkbox', { name: /Atajos de una sola tecla/ }))
    expect(localStorage.getItem('rastro.shortcuts.single')).toBeNull()
    await u.keyboard('{Escape}')
    await u.keyboard('l')
    expect(screen.getByRole('region', { name: 'Lista de entidades' })).toBeInTheDocument()
  })

  it('un atajo de una tecla no actúa con el foco en una barra o un botón fuera de la página del grafo', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const outside = document.createElement('button')
    document.body.append(outside)
    outside.focus()
    const u = userEvent.setup()
    await u.keyboard('l')
    expect(screen.queryByRole('region', { name: 'Lista de entidades' })).toBeNull()
    outside.remove()
  })

  it('los paneles son complementarios con nombre y llevan botón de cerrar; hay un enlace para saltar al lienzo', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    expect(screen.getByRole('complementary', { name: 'Paleta de entidades' })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Detalle' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cerrar la paleta' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cerrar el detalle' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Saltar al lienzo' })).toBeInTheDocument()
  })

  it('el modo selección de la barra alterna el arrastre del fondo', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    const b = screen.getByRole('button', { name: /^Modo selección/ })
    expect(b).toHaveAttribute('aria-pressed', 'false')
    await u.click(b)
    expect(b).toHaveAttribute('aria-pressed', 'true')
    expect(useGraphStore.getState().selectMode).toBe(true)
    await u.click(b)
    expect(useGraphStore.getState().selectMode).toBe(false)
  })

  it('los recuentos llevan plural y separador de miles', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    expect(screen.getByText('1 entidad, 0 enlaces')).toBeInTheDocument()
    fireEvent.paste(document.body, { clipboardData: { getData: () => 'ejemplo.org\n192.0.2.9' } })
    expect(await screen.findByText('3 entidades, 0 enlaces')).toBeInTheDocument()
    expect(await screen.findByText(/Pegado: 2 entidades nuevas\./)).toBeInTheDocument()
  })

  it('el botón de automatización abre el panel con triggers y programación, y lo cierra', async () => {
    backend('analyst', 'editor')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    const b = screen.getByRole('button', { name: 'Automatización del grafo' })
    expect(b).toHaveAttribute('aria-pressed', 'false')
    await u.click(b)
    const panel = await screen.findByRole('region', { name: 'Automatización' })
    expect(b).toHaveAttribute('aria-pressed', 'true')
    expect(within(panel).getByRole('tab', { name: 'Triggers' })).toHaveAttribute('aria-selected', 'true')
    await u.click(within(panel).getByRole('tab', { name: 'Programación' }))
    expect(await within(panel).findByRole('button', { name: 'Nueva programación' })).toBeInTheDocument()
    await u.click(within(panel).getByRole('button', { name: 'Cerrar la automatización' }))
    expect(screen.queryByRole('region', { name: 'Automatización' })).toBeNull()
    expect(screen.getByRole('heading', { name: /Detalle|Sin selección/ })).toBeInTheDocument()
  })

  it('en modo lectura el panel de automatización se ve, sin controles para crear', async () => {
    backend('viewer', 'viewer')
    page()
    await screen.findByTestId('canvas')
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Automatización del grafo' }))
    const panel = await screen.findByRole('region', { name: 'Automatización' })
    await u.click(within(panel).getByRole('tab', { name: 'Programación' }))
    expect(await within(panel).findByText(/modo lectura/)).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Nueva programación' })).toBeNull()
  })
})
