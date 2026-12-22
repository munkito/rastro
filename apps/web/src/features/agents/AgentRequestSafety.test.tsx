import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import type { AgentRequest } from './api'
import { AgentRequestsPage } from './AgentRequestsPage'
import { request } from './testkit'

afterEach(() => vi.restoreAllMocks())

const { entities: _e, ...base } = request()
void _e
const item = (over: Partial<AgentRequest> = {}): AgentRequest => ({ ...base, entity_count: 1, ...over })
const machine = (over: Partial<AgentRequest> = {}) =>
  request({
    kind: 'machine', transform: null, transform_name: 'DNS completo', reasons: ['machine'], disclaimer: null,
    machine: { ref: 'osint.dns', display_name: 'DNS completo', definition_sha256: 'x' },
    entities: [
      { id: 'e1', type_id: 'rastro.Domain', value: 'example.com' },
      { id: 'e2', type_id: 'rastro.EmailAddress', value: 'bob@example.org' },
    ],
    ...over,
  })
const open = (id = 'r1') =>
  renderApp(
    <Routes>
      <Route path="/agent-requests" element={<AgentRequestsPage />} />
    </Routes>,
    `/agent-requests?request=${id}`,
  )
const list = (...items: AgentRequest[]) => ({ 'GET /api/agent-requests?': { body: { items, pending: items.length } } })
const APPROVE = 'Aprobar y ejecutar'

describe('F1: la machine enseña sus entidades', () => {
  it('el diálogo de una machine lista tipo y valor de cada entidad y su recuento', async () => {
    fakeServer({ 'GET /api/agent-requests/r1': { body: machine() }, ...list(item({ kind: 'machine', entity_count: 2 })) })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('example.com')).toBeInTheDocument()
    expect(within(dialog).getByText('rastro.Domain')).toBeInTheDocument()
    expect(within(dialog).getByText('bob@example.org')).toBeInTheDocument()
    expect(within(dialog).getByText('rastro.EmailAddress')).toBeInTheDocument()
    expect(within(dialog).getByRole('list', { name: /Entidades/ })).toBeInTheDocument()
    expect(within(dialog).getByText('2 entidades')).toBeInTheDocument()
  })

  it('el resumen de la lista de una machine incluye el número de entidades', async () => {
    fakeServer({ ...list(item({ kind: 'machine', transform: null, transform_name: 'DNS completo', entity_count: 3, machine: { ref: 'osint.dns', display_name: 'DNS completo', definition_sha256: 'x' } })) })
    open('none')
    expect(await screen.findByText('Machine DNS completo sobre 3 entidades')).toBeInTheDocument()
  })

  it('mientras el detalle carga, «Aprobar» está deshabilitado', async () => {
    let release: () => void = () => {}
    const gate = new Promise<void>((res) => (release = res))
    fakeServer({ 'GET /api/agent-requests/r1': async () => (await gate, { body: machine() }), ...list(item({ kind: 'machine' })) })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: APPROVE })).toBeDisabled()
    release()
    await within(dialog).findByText('example.com')
    await waitFor(() => expect(within(dialog).getByRole('button', { name: APPROVE })).toBeEnabled())
  })

  it('si el detalle falla, «Aprobar» sigue deshabilitado y se explica por qué', async () => {
    fakeServer({ 'GET /api/agent-requests/r1': { status: 500, body: { detail: 'boom' } }, ...list(item()) })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/No se pudo cargar la solicitud/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: APPROVE })).toBeDisabled()
    expect(within(dialog).getByText(/No se puede aprobar sin ver las entidades/)).toBeInTheDocument()
  })

  it('si el detalle llega sin lista de entidades, no se puede aprobar y se explica por qué', async () => {
    const { entities: _x, ...noEntities } = machine()
    void _x
    fakeServer({ 'GET /api/agent-requests/r1': { body: noEntities }, ...list(item({ kind: 'machine' })) })
    open()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/No se puede aprobar sin ver las entidades/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: APPROVE })).toBeDisabled()
  })

  it('no se puede aprobar con el teclado mientras no hay entidades (no hay POST)', async () => {
    const srv = fakeServer({ 'GET /api/agent-requests/r1': { status: 500, body: { detail: 'boom' } }, ...list(item()) })
    const u = userEvent.setup()
    open()
    const dialog = await screen.findByRole('dialog')
    await u.click(within(dialog).getByRole('button', { name: APPROVE }))
    expect(srv.sent('POST')).toHaveLength(0)
  })
})

describe('F11 y F14: el texto del agente no puede disfrazarse', () => {
  const RLO = 'https://x@evil.example/\u202Emoc.lapyap'

  it('un valor con U+202E y ancho cero se enseña escapado, aislado en LTR y con aviso', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ entities: [{ id: 'e1', type_id: 'rastro.URL', value: `${RLO}\u200B\u2066` }] }) },
      ...list(item()),
    })
    open()
    const dialog = await screen.findByRole('dialog')
    const shown = await within(dialog).findByText(/evil\.example/)
    expect(shown).toHaveTextContent('https://x@evil.example/<U+202E>moc.lapyap<U+200B><U+2066>')
    expect(shown.textContent).not.toMatch(/[\u202A-\u202E\u2066-\u2069\u200B-\u200F]/)
    expect(shown.closest('[dir="ltr"]')).not.toBeNull()
    expect(shown.closest('[dir="ltr"]')).toHaveStyle({ unicodeBidi: 'isolate' })
    expect(within(dialog).getAllByText('contiene caracteres ocultos').length).toBeGreaterThan(0)
  })

  it('un valor normal no lleva aviso', async () => {
    fakeServer({ 'GET /api/agent-requests/r1': { body: request() }, ...list(item()) })
    open()
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText('ana@example.com')
    expect(within(dialog).queryByText('contiene caracteres ocultos')).toBeNull()
  })

  it('las claves y los valores de los ajustes con controles se escapan y se avisa', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': { body: request({ settings: { 'reg\u202Eion': 'e\u0007u\u200B', depth: 3, nested: { a: '\u200B' } } }) },
      ...list(item()),
    })
    open()
    const dialog = await screen.findByRole('dialog')
    expect((await within(dialog).findByText(/reg<U\+202E>ion/)).closest('li')).toHaveTextContent('reg<U+202E>ion: e<U+0007>u<U+200B>')
    const settings = within(dialog).getByText(/depth/)
    expect(settings).toHaveTextContent('depth: 3')
    expect(within(dialog).getByText(/nested/).textContent).toContain('<U+200B>')
    expect(/\p{Cc}|\p{Cf}/u.test(dialog.textContent ?? '')).toBe(false)
    expect(within(dialog).getAllByText('contiene caracteres ocultos').length).toBeGreaterThan(0)
  })

  it('el motivo se etiqueta como escrito por el agente (sin verificar) y se escapa', async () => {
    fakeServer({ 'GET /api/agent-requests/r1': { body: request({ reason_text: 'Mi propio dominio\u202Elapyap' }) }, ...list(item()) })
    open()
    const dialog = await screen.findByRole('dialog')
    const label = await within(dialog).findByText('Motivo que da el agente (sin verificar)')
    const reason = within(label.closest('div')!).getByText(/Mi propio dominio/)
    expect(reason).toHaveTextContent('Mi propio dominio<U+202E>lapyap')
    expect(within(label.closest('div')!).getByText('contiene caracteres ocultos')).toBeInTheDocument()
  })

  it('el nombre del token, el del grafo y el de la machine también se escapan', async () => {
    fakeServer({
      'GET /api/agent-requests/r1': {
        body: machine({ graph_name: 'Grafo\u202E1', token: { id: 't1', name: 'Bot\u200Bx', prefix: 'rst_pat_Ab3x' }, transform_name: 'DNS\u202Ecompleto', machine: { ref: 'osint.dns', display_name: 'DNS\u202Ecompleto', definition_sha256: 'x' } }),
      },
      ...list(item()),
    })
    open()
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText('example.com')
    expect(dialog.textContent).toContain('Grafo<U+202E>1')
    expect(dialog.textContent).toContain('Bot<U+200B>x')
    expect(dialog.textContent).toContain('DNS<U+202E>completo')
    expect(dialog.textContent).not.toMatch(/[\u202E\u200B]/)
  })

  it('la lista escapa los nombres del resumen', async () => {
    fakeServer({ ...list(item({ transform_name: 'Cor\u202Ereo' })) })
    open('none')
    expect(await screen.findByText('Cor<U+202E>reo sobre 1 entidad')).toBeInTheDocument()
  })
})
