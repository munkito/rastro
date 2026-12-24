import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { EntityType } from '@/lib/catalog.generated'
import { mockFetch, renderApp } from '@/test/utils'
import { useGraphStore } from '../../store'
import { FakeServer } from '../../sync/fakeServer'
import { entity } from '../../sync/testkit'
import type { Link } from '../../sync/types'
import type { EntityFact } from './facts'
import { TypedDetail } from './TypedDetail'

const ty = (id: string, name: string): EntityType =>
  ({ id, display_name: name, display_name_en: name, category: 'infrastructure', base: null, ancestors: [], value_property: 'value',
    display_property: 'value', normalizer: 'none', sample_value: 'x', regex_detect: null, detect_priority: 0, icon: 'x', properties: [] }) as unknown as EntityType
const L = (id: string, s: string, t: string, label: string): Link =>
  ({ id, source_id: s, target_id: t, label, properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 })
const F = (f: Partial<EntityFact>): EntityFact => ({ package: 'core', id: 'x', label: 'X', label_en: 'X', format: 'text', from: [], ...f })

const DETAILS: Record<string, EntityFact[]> = {
  'rastro.Domain': [
    F({ id: 'registrar', label: 'Registrador', property: ['registrar'], from: ['core.rdap.domain'] }),
    F({ id: 'expires', label: 'Caduca', property: ['expires_at'], format: 'date', from: ['core.rdap.domain'] }),
    F({ id: 'ns', label: 'NS', neighbors: { types: ['rastro.NSRecord'], show: 'list' }, from: ['core.dns.domain_to_ns'] }),
    F({ id: 'web', label: 'Web', property: ['site'], format: 'url' }),
  ],
}
const st = () => useGraphStore.getState()

async function open() {
  const server = new FakeServer()
  server.seed(
    [
      entity('d', { type_id: 'rastro.Domain', value: 'ex.com', properties: { registrar: 'Reg SA', site: 'javascript:alert(1)' } }),
      entity('n', { type_id: 'rastro.NSRecord', value: 'a.ns.net' }),
    ],
    [L('l1', 'd', 'n', 'NS')],
  )
  await st().open({ transport: server, types: [ty('rastro.Domain', 'Dominio'), ty('rastro.NSRecord', 'Registro NS')], icons: {}, readOnly: false })
}

describe('panel por tipo (F6c-01)', () => {
  afterEach(() => {
    st().close()
    vi.unstubAllGlobals()
  })

  it('pinta lo guardado, «sin datos» con Consultar y no pide nada a ninguna fuente', async () => {
    const fetchFn = mockFetch((url) => (url.includes('/catalog/entity-details') ? { body: DETAILS } : { status: 500 }))
    await open()
    const onConsult = vi.fn()
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} onConsult={onConsult} />)
    expect(await screen.findByText('Reg SA')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'a.ns.net' })).toBeInTheDocument()
    expect(screen.getAllByText('sin datos')).toHaveLength(1) // la caducidad; la URL peligrosa se pinta como texto, sin enlace
    expect(screen.getByText('javascript:alert(1)').tagName).toBe('SPAN')
    await userEvent.click(screen.getByRole('button', { name: 'Consultar: Caduca' }))
    expect(onConsult).toHaveBeenCalledWith(['core.rdap.domain'])
    const urls = fetchFn.mock.calls.map((c) => String(c[0]))
    expect(urls.every((u) => u.includes('/api/catalog/entity-details'))).toBe(true)
  })

  it('pulsar una vecina la selecciona', async () => {
    mockFetch(() => ({ body: DETAILS }))
    await open()
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} />)
    await userEvent.click(await screen.findByRole('button', { name: 'a.ns.net' }))
    expect(st().selection).toEqual(['n'])
  })

  it('conexiones por tipo y sin «Consultar» si no hay callback', async () => {
    mockFetch(() => ({ body: DETAILS }))
    await open()
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} />)
    await waitFor(() => expect(screen.getByText('1 enlace en total')).toBeInTheDocument())
    expect(screen.getByText('Registro NS')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Consultar: Caduca' })).toBeNull()
  })

  it('si el catálogo de datos falla, quedan las conexiones', async () => {
    mockFetch(() => ({ status: 500 }))
    await open()
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} />)
    expect(await screen.findByText('Conexiones')).toBeInTheDocument()
    expect(screen.queryByText('Datos de esta entidad')).toBeNull()
  })

  it('cada dato dice de dónde sale: la fuente del transform o «a mano» (F8)', async () => {
    mockFetch(() => ({ body: DETAILS }))
    const server = new FakeServer()
    const rdap = { transform_id: 'core.rdap.domain', source_name: 'RDAP de IANA', executed_at: '2026-12-24T00:00:00Z' }
    server.seed(
      [
        entity('d', { type_id: 'rastro.Domain', value: 'ex.com', properties: { registrar: 'Reg SA', site: 'https://ex.com' }, provenance: [rdap] }),
        entity('n', { type_id: 'rastro.NSRecord', value: 'a.ns.net' }),
      ],
      [L('l1', 'd', 'n', 'NS')],
    )
    await st().open({ transport: server, types: [ty('rastro.Domain', 'Dominio'), ty('rastro.NSRecord', 'Registro NS')], icons: {}, readOnly: false })
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} />)
    expect(await screen.findByText('Fuente: RDAP de IANA')).toHaveAttribute('title', 'core.rdap.domain')
    // la web no la trae ningún transform del `from` y el enlace NS se dibujó a mano
    expect(screen.getAllByText('Añadido a mano o importado')).toHaveLength(2)
  })

  it('muchas fuentes: la línea de procedencia enseña las primeras y cuenta el resto (F8)', async () => {
    mockFetch(() => ({ body: DETAILS }))
    const server = new FakeServer()
    const provs = ['A', 'B', 'C', 'D', 'E', 'F'].map((n) => ({ transform_id: `core.x.${n}`, source_name: `Fuente ${n}`, executed_at: '2026-12-24T00:00:00Z' }))
    server.seed([entity('d', { type_id: 'rastro.Domain', value: 'ex.com', properties: { registrar: 'Reg SA' }, provenance: provs })], [])
    DETAILS['rastro.Domain']![0]!.from = provs.map((p) => p.transform_id)
    await st().open({ transport: server, types: [ty('rastro.Domain', 'Dominio')], icons: {}, readOnly: false })
    renderApp(<TypedDetail entity={st().engine!.model.entities.get('d')!} />)
    const line = await screen.findByText(/^Fuente: Fuente A/)
    expect(line).toHaveTextContent('Fuente: Fuente A · Fuente B · Fuente C · Fuente D · +2')
    expect(line).toHaveAttribute('title', expect.stringContaining('core.x.F'))
    DETAILS['rastro.Domain']![0]!.from = ['core.rdap.domain']
  })
})
