import { act, fireEvent, render as rtlRender, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '@/test/utils'
import type { EntityType } from '@/lib/catalog.generated'
import { useGraphStore } from '../store'
import { FakeServer } from '../sync/fakeServer'
import { entity } from '../sync/testkit'
import type { Link } from '../sync/types'
import { DetailPanel } from './DetailPanel'
import { Markdown } from './Markdown'
import { humanize } from './PropertiesForm'
import { parseProp } from './validate'

const Person = {
  id: 'rastro.Person', display_name: 'Persona', display_name_en: 'Person', category: 'personal', base: null, ancestors: [],
  value_property: 'name', display_property: 'name', normalizer: 'none', sample_value: 'Ana', regex_detect: null, detect_priority: 0, icon: 'x',
  properties: [
    { name: 'name', type: 'string', required: true, matching: 'strict', validation: null },
    { name: 'age', type: 'int', required: false, matching: 'loose', validation: null },
    { name: 'email', type: 'email', required: true, matching: 'loose', validation: null },
    { name: 'active', type: 'bool', required: false, matching: 'loose', validation: null },
  ],
} as unknown as EntityType
const link: Link = { id: 'l1', source_id: 'p', target_id: 'q', label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 }
const st = () => useGraphStore.getState()
// el panel por tipo (F6c) lee `/catalog/entity-details`; aquí sin datos por tipo
const render = (ui: ReactElement) => {
  mockFetch(() => ({ body: {} }))
  return rtlRender(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)
}
afterEach(() => vi.unstubAllGlobals())

async function open(readOnly = false, over = {}) {
  const server = new FakeServer()
  server.seed(
    [entity('p', { type_id: 'rastro.Person', value: 'Ana', properties: { email: 'a@b.co' }, ...over }), entity('q', { type_id: 'rastro.Person', value: 'Luis' })],
    [link],
  )
  await st().open({ transport: server, types: [Person], icons: {}, readOnly })
  return server
}

describe('panel de detalle', () => {
  beforeEach(() => undefined)
  afterEach(() => st().close())

  it('sin selección muestra el estado vacío', async () => {
    await open()
    render(<DetailPanel />)
    expect(screen.getByText('Selecciona una entidad para ver su detalle.')).toBeInTheDocument()
  })

  it('edita el valor y una propiedad; el valor inválido se explica y no se envía', async () => {
    const server = await open()
    st().select(['p'])
    render(<DetailPanel />)
    const u = userEvent.setup()
    const age = screen.getByLabelText('Age')
    await u.type(age, 'abc{Enter}')
    expect(screen.getByText('Escribe un número entero.')).toBeInTheDocument()
    await u.clear(age)
    await u.type(age, '42{Enter}')
    await act(() => st().engine!.drain())
    expect(server.entities.get('p')!.properties).toMatchObject({ age: 42, email: 'a@b.co' })
    const mail = screen.getByLabelText('Correo electrónico *')
    await u.clear(mail)
    await u.tab()
    expect(screen.getByText('Este campo es obligatorio.')).toBeInTheDocument()
    expect(server.entities.get('p')!.properties.email).toBe('a@b.co')
    const val = screen.getByLabelText('Valor')
    await u.clear(val)
    await u.type(val, 'Ana María{Enter}')
    await act(() => st().engine!.drain())
    expect(server.entities.get('p')!.value).toBe('Ana María')
  })

  it('bookmark con sus 7 valores, peso, fijar y overlays', async () => {
    const server = await open()
    st().select(['p'])
    render(<DetailPanel />)
    const u = userEvent.setup()
    expect(screen.getAllByRole('radio')).toHaveLength(7)
    await u.click(screen.getByRole('radio', { name: 'Rojo' }))
    const w = screen.getByRole('spinbutton')
    fireEvent.change(w, { target: { value: '70' } })
    fireEvent.blur(w)
    await u.click(screen.getByRole('button', { name: 'Fijar la entidad' }))
    await u.click(screen.getByRole('button', { name: 'Añadir superposición' }))
    await act(() => st().engine!.drain())
    expect(server.entities.get('p')).toMatchObject({ bookmark: 'red', weight: 70, pinned: true })
    expect(server.entities.get('p')!.overlays).toHaveLength(1)
  })

  it('el bookmark se maneja con flechas del teclado', async () => {
    await open()
    st().select(['p'])
    render(<DetailPanel />)
    const u = userEvent.setup()
    screen.getByRole('radio', { name: 'Sin marcador' }).focus()
    await u.keyboard('{ArrowRight}')
    expect(st().engine!.model.entities.get('p')!.bookmark).toBe('red')
  })

  it('nota en markdown: se ve renderizada y se edita', async () => {
    const server = await open(false, { note: '**hola**' })
    st().select(['p'])
    render(<DetailPanel />)
    expect(screen.getByText('hola').tagName).toBe('STRONG')
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Editar nota' }))
    const ta = screen.getByRole('textbox', { name: 'Nota' })
    await u.clear(ta)
    await u.type(ta, 'nueva')
    await u.click(screen.getByRole('button', { name: 'Guardar cambios' }))
    await act(() => st().engine!.drain())
    expect(server.entities.get('p')!.note).toBe('nueva')
  })

  it('la procedencia vacía tiene un estado claro y la llena muestra la tarjeta', async () => {
    await open(false, { provenance: [{ transform_id: 'dns.resolve', transform_version: '1.0', source_name: 'crt.sh', source_url: 'https://crt.sh', executed_by: 'ana', executed_at: '2026-12-01T10:00:00Z', raw_response_sha256: 'a'.repeat(64) }] })
    st().select(['p'])
    const { unmount } = render(<DetailPanel />)
    expect(screen.getByText('dns.resolve')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'crt.sh' })).toHaveAttribute('rel', expect.stringContaining('noopener'))
    expect(screen.getByText('aaaaaaaaaaaa…')).toHaveClass('font-mono')
    unmount()
    st().select(['q'])
    render(<DetailPanel />)
    expect(screen.getByText(/Sin procedencia/)).toBeInTheDocument()
  })

  it('la procedencia va antes que las propiedades y pliega las aportaciones antiguas', async () => {
    const old = { transform_id: 'core.dns.domain_to_ipv4', executed_at: '2026-12-01T10:00:00Z' }
    const recent = { transform_id: 'core.ripestat.ip_to_as', executed_at: '2026-12-10T10:00:00Z' }
    await open(false, { provenance: [old, recent] })
    st().select(['p'])
    render(<DetailPanel />)
    const prov = screen.getByRole('region', { name: 'Procedencia' })
    const props = screen.getByRole('region', { name: 'Propiedades' })
    expect(prov.compareDocumentPosition(props) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // la más reciente, a la vista; la antigua, dentro del desplegable cerrado
    expect(screen.getByText('core.ripestat.ip_to_as')).toBeVisible()
    const more = screen.getByText('Ver 1 procedencia anterior')
    expect(more.closest('details')).not.toHaveAttribute('open')
    expect(more.closest('details')).toContainElement(screen.getByText('core.dns.domain_to_ipv4'))
  })

  it('detalle de un enlace: edita etiqueta, dirección, estilo y grosor con update_link', async () => {
    const server = await open()
    st().selectLinks(['l1'])
    render(<DetailPanel />)
    const u = userEvent.setup()
    await u.type(screen.getByLabelText('Etiqueta'), 'resuelve a{Enter}')
    await u.selectOptions(screen.getByLabelText('Dirección'), 'both')
    await u.selectOptions(screen.getByLabelText('Estilo'), 'dotted')
    await u.selectOptions(screen.getByLabelText('Grosor (1 a 10)'), '7')
    await act(() => st().engine!.drain())
    expect(server.links.get('l1')).toMatchObject({ label: 'resuelve a', direction: 'both', style: 'dotted', thickness: 7 })
    expect(server.posts.flatMap((p) => p.ops.map((o) => o.type))).toEqual(['update_link', 'update_link', 'update_link', 'update_link'])
  })

  it('varios elementos: resumen y acciones comunes', async () => {
    const server = await open()
    st().select(['p', 'q'])
    st().selectLinks(['l1'], 'add')
    render(<DetailPanel />)
    expect(screen.getByText('2 entidades, 1 enlace')).toBeInTheDocument()
    const u = userEvent.setup()
    await u.click(screen.getByRole('radio', { name: 'Azul' }))
    await u.click(screen.getByRole('button', { name: 'Fijar la selección' }))
    await act(() => st().engine!.drain())
    expect([...server.entities.values()].map((e) => [e.bookmark, e.pinned])).toEqual([['blue', true], ['blue', true]])
    await u.click(screen.getByRole('button', { name: 'Borrar 2 entidades, 1 enlace' }))
    await act(() => st().engine!.drain())
    expect(server.entities.size).toBe(0)
  })

  it('en solo lectura todos los campos están deshabilitados', async () => {
    await open(true)
    st().select(['p'])
    render(<DetailPanel />)
    for (const el of screen.getAllByRole('textbox')) expect(el).toBeDisabled()
    for (const r of screen.getAllByRole('radio')) expect(r).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Editar nota' })).toBeNull()
  })
})

describe('markdown seguro', () => {
  it('no deja pasar HTML crudo, imágenes ni enlaces javascript:', () => {
    const { container } = render(
      <Markdown>{'<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n![t](https://track.example/p.png)\n\n[mal](javascript:alert(1)) [bien](https://ok.example)\n\n<b onclick="x()">negrita</b>'}</Markdown>,
    )
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('b')).toBeNull()
    expect(container.querySelector('[onerror],[onclick]')).toBeNull()
    expect(container.querySelector('a[href^="javascript"]')).toBeNull()
    const ok = within(container).getByRole('link', { name: 'bien' })
    expect(ok).toHaveAttribute('target', '_blank')
    expect(ok).toHaveAttribute('rel', 'noopener noreferrer nofollow')
  })
})

describe('validación de propiedades', () => {
  const p = (type: string, extra = {}) => ({ name: 'x', type, required: false, matching: 'loose', validation: null, ...extra }) as never
  it('por tipo', () => {
    expect(parseProp(p('int'), '12')).toEqual({ ok: true, value: 12 })
    expect(parseProp(p('int'), '1.5')).toEqual({ ok: false, error: 'int' })
    expect(parseProp(p('float'), '1.5')).toEqual({ ok: true, value: 1.5 })
    expect(parseProp(p('ip'), '192.0.2.1').ok).toBe(true)
    expect(parseProp(p('ip'), '999.1.1.1').ok).toBe(false)
    expect(parseProp(p('ip'), '2001:db8::1').ok).toBe(true)
    expect(parseProp(p('url'), 'nope')).toEqual({ ok: false, error: 'url' })
    expect(parseProp(p('date'), '2026-13-40').ok).toBe(false)
    expect(parseProp(p('string[]'), 'a, b ,c')).toEqual({ ok: true, value: ['a', 'b', 'c'] })
    expect(parseProp(p('json'), '{"a":1}')).toEqual({ ok: true, value: { a: 1 } })
    expect(parseProp(p('json'), '{')).toEqual({ ok: false, error: 'json' })
  })
  it('obligatorio, vacío y regex del catálogo', () => {
    expect(parseProp(p('string', { required: true }), ' ')).toEqual({ ok: false, error: 'required' })
    expect(parseProp(p('string'), '')).toEqual({ ok: true, value: undefined })
    // `true`: tipo del catálogo propio; la validación de un paquete instalado solo la aplica el servidor (F6c)
    expect(parseProp(p('string', { validation: '^[A-Z]{2}$' }), 'ab', true)).toEqual({ ok: false, error: 'pattern' })
    expect(parseProp(p('string', { validation: '(' }), 'ab', true).ok).toBe(true)
  })

  it('no muestra la propiedad «value» heredada de rastro.Unknown cuando el valor sale de otra propiedad', async () => {
    const server = new FakeServer()
    const inherited = { name: 'value', type: 'string', required: true, matching: 'strict', validation: null }
    const T = { ...Person, properties: [inherited, ...Person.properties, { name: 'whois_info', type: 'string', required: false, matching: 'loose', validation: null }] } as unknown as EntityType
    server.seed([entity('p', { type_id: 'rastro.Person', value: 'Ana', properties: { email: 'a@b.co' } })])
    await st().open({ transport: server, types: [T], icons: {}, readOnly: false })
    st().select(['p'])
    render(<DetailPanel />)
    expect(screen.queryByLabelText(/^Value/)).toBeNull()
    expect(screen.getByLabelText('Datos WHOIS')).toBeInTheDocument()
    // y solo hay un campo «Valor»
    expect(screen.getAllByLabelText(/^Valor/)).toHaveLength(1)
  })

  it('las etiquetas de propiedades sin traducción se muestran legibles', () => {
    expect(humanize('whois_info')).toBe('Whois info')
    expect(humanize('first-seen')).toBe('First seen')
    expect(humanize('ipAddress')).toBe('Ip address')
    expect(humanize('x')).toBe('X')
  })

  it('la procedencia de un enlace tiene su propio texto', async () => {
    await open()
    st().selectLinks(['l1'])
    render(<DetailPanel />)
    expect(screen.getByText(/este enlace se creó a mano/)).toBeInTheDocument()
    expect(screen.queryByText(/esta entidad se creó a mano/)).toBeNull()
  })

  it('la cita del markdown lleva fondo y no borde lateral', () => {
    const { container } = render(<Markdown>{'> cita'}</Markdown>)
    const cls = container.firstElementChild!.className
    expect(cls).toContain('[&_blockquote]:bg-panel-2')
    expect(cls).not.toContain('border-l')
  })
})
