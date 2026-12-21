import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { FakeServer } from '@/features/graph/sync/fakeServer'
import { entity } from '@/features/graph/sync/testkit'
import { TYPES } from '@/features/graph/testTypes'
import { axeViolations } from '@/features/machines/fakeServer'
import { mockFetch, renderApp } from '@/test/utils'
import type { TransformInfo } from './api'
import { DisclaimerDialog } from './DisclaimerDialog'
import { sockets, useRuns } from './runs'
import { groupBySet, isInherited, targetsOf, TransformMenu } from './TransformMenu'

const tr = (over: Partial<TransformInfo>): TransformInfo => ({
  id: 'core.dns.domain_to_ipv4', version: '1.0.0', display_name: 'A Direcciones IPv4', description: '', set: 'core.dns', source: 'DNS',
  inputs: ['rastro.DNSName'], outputs: ['rastro.IPv4Address'], settings: {}, personal_data: false, active: false, disclaimer: null,
  disclaimer_accepted: false, requires_api_key: null, applies_to: ['rastro.Domain'],
  quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over,
})
const A = tr({})
const MX = tr({ id: 'core.dns.domain_to_mx', display_name: 'MX Servidores de correo', active: true })
const RDAP = tr({
  id: 'core.rdap.domain', display_name: 'RDAP del dominio', set: 'core.rdap', source: 'RDAP', inputs: ['rastro.Domain'],
  personal_data: true, disclaimer: 'Condiciones de los registros', requires_api_key: 'x',
  quota: { daily: 10, monthly: null, used: { day: 4, month: 4 } },
})
const RUN = {
  id: 'r1', graph_id: 'g1', transform_id: A.id, transform_version: '1.0.0', status: 'queued', limit: 12, total: 1, finished: 0,
  failed: 0, created_at: null, jobs: [{ id: 'j1', input_entity_id: 'a', status: 'queued', cached: false, results: 0, error: null }],
}

describe('funciones del menú', () => {
  it('agrupa por set, ordena y filtra', () => {
    expect(groupBySet([RDAP, MX, A], '').map(([s, l]) => [s, l.map((x) => x.display_name)])).toEqual([
      ['core.dns', ['A Direcciones IPv4', 'MX Servidores de correo']],
      ['core.rdap', ['RDAP del dominio']],
    ])
    expect(groupBySet([RDAP, MX, A], 'rdap').map(([s]) => s)).toEqual(['core.rdap'])
  })
  it('heredado y entidades a las que aplica', () => {
    expect([isInherited(A), isInherited(RDAP)]).toEqual([true, false])
    const types: Record<string, string> = { a: 'rastro.Domain', b: 'rastro.IPv4Address' }
    expect(targetsOf(A, ['a', 'b'], (id) => types[id])).toEqual(['a'])
  })
})

describe('menú contextual de transforms', () => {
  beforeEach(async () => {
    const server = new FakeServer()
    server.seed([entity('a'), entity('b', { type_id: 'rastro.IPv4Address', value: '192.0.2.1' })])
    await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    sockets.make = () => ({ close() {}, onmessage: null, onclose: null }) as unknown as WebSocket
    useRuns.getState().bind('g1')
    useRuns.getState().openMenu({ x: 10, y: 10, ids: ['a', 'b'] })
  })
  afterEach(() => {
    useRuns.getState().bind(null)
    useGraphStore.getState().close()
    vi.unstubAllGlobals()
  })

  it('muestra los aplicables con sus marcas y lanza con el límite elegido', async () => {
    const fetch = mockFetch((url) => {
      if (url.startsWith('/api/transforms?')) return { body: [A, MX, RDAP] }
      if (url === '/api/graphs/g1/runs') return { status: 202, body: RUN }
      return { status: 404 }
    })
    const u = userEvent.setup()
    renderApp(<TransformMenu />)
    expect(await screen.findByRole('menuitem', { name: /A Direcciones IPv4/ })).toBeInTheDocument()
    expect(fetch.mock.calls.map(([u]) => String(u)).find((u) => u.startsWith('/api/transforms?type='))).toContain('type=rastro.Domain')
    expect(screen.getByRole('menuitem', { name: /RDAP del dominio/ })).toHaveAccessibleName(/clave de API.*datos personales/i)
    expect(screen.getByRole('menuitem', { name: /MX Servidores de correo/ })).toHaveAccessibleName(/deja rastro en el objetivo/i)
    expect(screen.getByRole('menuitem', { name: /A Direcciones IPv4/ })).not.toHaveAccessibleName(/deja rastro/i)
    expect(screen.getAllByText('activo', { selector: 'span[aria-hidden]' })).toHaveLength(1)
    expect(screen.getAllByText('heredado')).toHaveLength(3) // dos transforms y la leyenda
    expect(screen.getByText(/quedan 6 de 10 hoy/)).toBeInTheDocument()
    expect(screen.getAllByText(/aplica a 1 de 2/).length).toBeGreaterThan(0)
    await u.selectOptions(screen.getByRole('combobox'), '256')
    await u.click(screen.getByRole('menuitem', { name: /A Direcciones IPv4/ }))
    await waitFor(() => expect(useRuns.getState().menu).toBeNull())
    const post = fetch.mock.calls.find(([url]) => url === '/api/graphs/g1/runs')!
    expect(JSON.parse(String(post[1]!.body))).toEqual({ transform_id: A.id, entity_ids: ['a'], limit: 256 })
    // la ejecución guarda el valor de la entrada para mostrarlo en «Salida de transforms»
    await waitFor(() => expect(useRuns.getState().runs[0]?.input).toBe(entity('a').value))
  })

  it('marca los transforms remotos con «remoto» y el servidor en el nombre accesible, junto a «activo»', async () => {
    const R = tr({ id: 'remote.ejemplo.saludo', display_name: 'Saludo remoto', set: 'remote.ejemplo', source: 'Remoto: ejemplo', remote: true, server: 'ejemplo', active: true })
    mockFetch(() => ({ body: [A, R] }))
    renderApp(<TransformMenu />)
    const item = await screen.findByRole('menuitem', { name: /Saludo remoto/ })
    expect(item).toHaveAccessibleName(/Remoto: servidor ejemplo/)
    expect(item).toHaveAccessibleName(/deja rastro en el objetivo/i)
    expect(within(item).getByText('remoto', { selector: 'span[aria-hidden]' })).toBeInTheDocument()
    expect(within(item).getByText('activo', { selector: 'span[aria-hidden]' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: /A Direcciones IPv4/ })).not.toHaveAccessibleName(/Remoto/)
    // el id técnico del set no sale en ningún sitio: la fuente va en la línea del transform
    expect(screen.queryByText('remote.ejemplo')).toBeNull()
    expect(within(item).getByText(/^Remoto: ejemplo/)).toBeInTheDocument()
  })

  it('los grupos llevan el nombre de la fuente y no el id del set; sin repetir lo de debajo', async () => {
    mockFetch(() => ({ body: [A, MX, RDAP] }))
    renderApp(<TransformMenu />)
    await screen.findByRole('menuitem', { name: /A Direcciones IPv4/ })
    const dns = screen.getByRole('group', { name: 'DNS' })
    expect(within(dns).getByText('DNS', { selector: 'span.truncate' })).toBeInTheDocument()
    expect(within(dns).getByRole('menuitem', { name: /Ejecutar los 2 de este set/ })).toBeInTheDocument()
    // la fuente ya está en el encabezado: las líneas de debajo no la repiten
    expect(within(dns).queryByText('DNS', { selector: 'span.block' })).toBeNull()
    expect(screen.queryByText('core.dns')).toBeNull()
    expect(screen.queryByText('core.rdap')).toBeNull()
    // un grupo de un solo transform no tiene encabezado: su fuente va en la propia línea
    const rdap = screen.getByRole('group', { name: 'RDAP' })
    expect(within(rdap).queryByRole('menuitem', { name: /Ejecutar/ })).toBeNull()
    expect(within(rdap).getByText(/^RDAP · /, { selector: 'span.block' })).toBeInTheDocument()
  })

  it('los iconos llevan nombre y tooltip, y la leyenda del pie explica cada marca, también «heredado»', async () => {
    mockFetch(() => ({ body: [A, MX, RDAP] }))
    renderApp(<TransformMenu />)
    await screen.findByRole('menuitem', { name: /A Direcciones IPv4/ })
    const rdap = screen.getByRole('menuitem', { name: /RDAP del dominio/ })
    expect(rdap.querySelector('[title="Necesita clave de API"]')).not.toBeNull()
    expect(rdap.querySelector('[title="Maneja datos personales"]')).not.toBeNull()
    expect(screen.getByRole('menuitem', { name: /MX Servidores/ }).querySelector('[title="Activo: deja rastro en el objetivo"]')).not.toBeNull()
    const legend = screen.getByRole('list', { name: 'Leyenda de las marcas' })
    expect(within(legend).getByText('Necesita clave de API')).toBeInTheDocument()
    expect(within(legend).getByText('Maneja datos personales')).toBeInTheDocument()
    expect(within(legend).getByText('Activo: deja rastro en el objetivo')).toBeInTheDocument()
    expect(within(legend).getByText(/^Heredado: acepta un tipo más general/)).toBeInTheDocument()
  })

  it('axe no encuentra fallos en el menú con su leyenda', async () => {
    mockFetch(() => ({ body: [A, MX, RDAP] }))
    renderApp(<TransformMenu />)
    await screen.findByRole('menuitem', { name: /A Direcciones IPv4/ })
    expect(await axeViolations()).toEqual([])
  })

  it('el teclado recorre los elementos y Escape cierra', async () => {
    mockFetch(() => ({ body: [A, MX] }))
    const u = userEvent.setup()
    renderApp(<TransformMenu />)
    await screen.findByRole('menuitem', { name: /A Direcciones/ })
    await u.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: /Ejecutar los 2/ })).toHaveFocus()
    await u.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: /A Direcciones/ })).toHaveFocus()
    await u.keyboard('{Escape}')
    expect(useRuns.getState().menu).toBeNull()
  })

  it('con disclaimer pide aceptarlo y después lanza aceptándolo', async () => {
    const fetch = mockFetch((url) => {
      if (url.startsWith('/api/transforms?')) return { body: [RDAP] }
      if (url === '/api/graphs/g1/runs') return { status: 202, body: { ...RUN, transform_id: RDAP.id } }
      return { status: 404 }
    })
    const u = userEvent.setup()
    renderApp(
      <>
        <TransformMenu />
        <DisclaimerDialog />
      </>,
    )
    await u.click(await screen.findByRole('menuitem', { name: /RDAP del dominio/ }))
    expect(await screen.findByRole('dialog')).toHaveTextContent('Condiciones de los registros')
    await u.click(screen.getByRole('button', { name: 'Aceptar y ejecutar' }))
    await waitFor(() => expect(useRuns.getState().pendingDisclaimer).toBeNull())
    const post = fetch.mock.calls.find(([url]) => url === '/api/graphs/g1/runs')!
    expect(JSON.parse(String(post[1]!.body))).toMatchObject({ transform_id: RDAP.id, entity_ids: ['a'], disclaimer_accepted: true })
  })

  it('un rechazo se explica sin cerrar el menú', async () => {
    mockFetch((url) => {
      if (url.startsWith('/api/transforms?')) return { body: [A] }
      return { status: 403, body: { detail: 'legal_basis_required', info: '' } }
    })
    const u = userEvent.setup()
    renderApp(<TransformMenu />)
    await u.click(await screen.findByRole('menuitem', { name: /A Direcciones/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/base jurídica válida/)
    expect(useRuns.getState().menu).not.toBeNull()
  })

  it('sin cuota hoy, el transform se marca y no se lanza', async () => {
    const spent = { ...RDAP, disclaimer: null, quota: { daily: 4, monthly: null, used: { day: 4, month: 4 } } }
    const fetch = mockFetch(() => ({ body: [spent] }))
    const u = userEvent.setup()
    renderApp(<TransformMenu />)
    const item = await screen.findByRole('menuitem', { name: /RDAP del dominio/ })
    expect(item).toHaveAttribute('aria-disabled', 'true')
    expect(item).toHaveTextContent('Cuota de hoy agotada')
    await u.click(item)
    expect(fetch.mock.calls.some(([url]) => url === '/api/graphs/g1/runs')).toBe(false)
  })

  it('si la lista no carga, lo explica y deja reintentar', async () => {
    let fail = true
    mockFetch(() => (fail ? { status: 500, body: { detail: 'x' } } : { body: [A] }))
    const u = userEvent.setup()
    renderApp(<TransformMenu />)
    expect(await screen.findByText(/No se pudo cargar la lista de transforms/)).toBeInTheDocument()
    fail = false
    await u.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByRole('menuitem', { name: /A Direcciones/ })).toBeInTheDocument()
  })

  it('un solo elemento del menú es tabulable y Tab fuera lo cierra', async () => {
    mockFetch(() => ({ body: [A, MX] }))
    const u = userEvent.setup()
    renderApp(
      <>
        <TransformMenu />
        <button type="button">fuera</button>
      </>,
    )
    await screen.findByRole('menuitem', { name: /A Direcciones/ })
    const tabbable = screen.getAllByRole('menuitem').filter((el) => el.tabIndex === 0)
    expect(tabbable).toHaveLength(1)
    expect(screen.getByRole('searchbox')).toHaveFocus()
    await u.tab({ shift: true }) // el menú va en un portal al final: hacia atrás se sale de él
    expect(screen.getByRole('button', { name: 'fuera' })).toHaveFocus()
    await waitFor(() => expect(useRuns.getState().menu).toBeNull())
  })
})
