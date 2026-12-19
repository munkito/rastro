import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as apiMod from '@/lib/api'
import { useViewStore } from '../analysis/viewStore'
import { NODE_SIZE } from '../graph/mirror'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import type { Link } from '../graph/sync/types'
import { TYPES } from '../graph/testTypes'
import { CATEGORICAL, SIZE_MAX, SIZE_MIN } from './scale'
import { recompute, resetViewlets, setViewlet, useViewletStore } from './store'
import { ViewDialog } from './ViewDialog'
import { LEGEND_MAX_PX } from './legendSize'
import { ViewletLegend } from './ViewletLegend'
import { ViewletMenu } from './ViewletMenu'

const L = (id: string, s: string, t: string): Link => ({ id, source_id: s, target_id: t, label: '', properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1 })
const st = () => useGraphStore.getState()
const attr = (id: string, k: string) => st().graph!.getNodeAttribute(id, k) as unknown

let calls: { path: string; method: string; body: unknown }[] = []
beforeEach(async () => {
  vi.useRealTimers()
  calls = []
  vi.spyOn(apiMod, 'api').mockImplementation(async (path: string, opts: { method?: string; body?: unknown } = {}) => {
    calls.push({ path, method: opts.method ?? 'GET', body: opts.body })
    return { data: {} } as never
  })
  useViewStore.getState().reset()
  const server = new FakeServer()
  // a es el centro (3 enlaces); d tiene riesgo en texto
  server.seed(
    [
      entity('a', { value: 'hub.com', properties: { riesgo: 9 } }),
      entity('b', { value: 'b.com', properties: { riesgo: 1 } }),
      entity('c', { value: 'c.com' }),
      entity('d', { value: 'd.com', properties: { riesgo: '5' } }),
    ],
    [L('ab', 'a', 'b'), L('ac', 'a', 'c'), L('ad', 'a', 'd')],
  )
  await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
  useViewletStore.setState({ graphId: 'g1' })
})
afterEach(() => {
  resetViewlets()
  st().close()
  vi.restoreAllMocks()
})

describe('aplicar un viewlet', () => {
  it('por grado: el centro al tamaño máximo, las hojas al mínimo; quitarlo devuelve el aspecto del tipo', async () => {
    const color = attr('a', 'color')
    await setViewlet({ kind: 'degree', view: null })
    expect(attr('a', 'size')).toBe(NODE_SIZE * SIZE_MAX)
    expect(attr('b', 'size')).toBe(NODE_SIZE * SIZE_MIN)
    expect(attr('a', 'color')).not.toBe(color)
    await setViewlet(null)
    expect(attr('a', 'size')).toBe(NODE_SIZE)
    expect(attr('a', 'color')).toBe(color)
  })

  it('lo oculto no cuenta: ocultando las hojas, nadie destaca', async () => {
    useViewStore.setState({ hidden: new Set(['b', 'c', 'd']) })
    await setViewlet({ kind: 'degree', view: null })
    expect(attr('a', 'size')).toBe(NODE_SIZE)
  })

  it('una entidad nueva conserva el aspecto mientras el viewlet sigue activo', async () => {
    await setViewlet({ kind: 'weight', view: null })
    st().engine!.model.listener?.entity('e', { ...entity('e', { value: 'e.com' }) })
    expect(attr('e', 'size')).toBeDefined()
    await recompute()
    expect(Number(attr('e', 'size'))).toBeGreaterThan(0)
  })

  it('comunidades en colores de la paleta', async () => {
    await setViewlet({ kind: 'community', view: null })
    expect(useViewletStore.getState().error).toBe(false)
    expect(CATEGORICAL).toContain(attr('a', 'color'))
  })

  it('vista propia: propiedad numérica (también en texto); sin valor, aspecto normal; solo tamaño no cambia el color', async () => {
    const color = attr('a', 'color')
    useViewletStore.setState({ views: [{ name: 'Riesgo', property: 'riesgo', scale: 'linear', size: true, color: false }] })
    await setViewlet({ kind: 'view', view: 'Riesgo' })
    expect(attr('a', 'size')).toBe(NODE_SIZE * SIZE_MAX)
    expect(attr('b', 'size')).toBe(NODE_SIZE * SIZE_MIN)
    expect(Number(attr('d', 'size'))).toBeGreaterThan(NODE_SIZE * SIZE_MIN)
    expect(attr('c', 'size')).toBe(NODE_SIZE)
    expect(attr('a', 'color')).toBe(color)
  })

  it('se recuerda en las preferencias del grafo (un solo PUT con todo)', async () => {
    await setViewlet({ kind: 'pagerank', view: null })
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true), { timeout: 2000 })
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.path).toBe('/graphs/g1/prefs')
    expect(put.body).toMatchObject({ viewlet: { kind: 'pagerank', view: null } })
  })
})

describe('menú, leyenda y nueva vista', () => {
  it('el menú elige la métrica y la leyenda la explica y la quita', async () => {
    const u = userEvent.setup()
    render(
      <>
        <ViewletMenu />
        <ViewletLegend />
      </>,
    )
    await u.click(screen.getByRole('button', { name: 'Ver por' }))
    await u.click(screen.getByRole('menuitemradio', { name: 'Enlaces en total' }))
    const legend = await screen.findByRole('region', { name: 'Leyenda: Enlaces en total' })
    // el alto máximo es el que reservan las distribuciones (dos sitios: Tailwind no lee la constante)
    expect(legend.className).toContain(`max-h-[${LEGEND_MAX_PX}px]`)
    await waitFor(() => expect(within(legend).getByText('Más grande y más intenso, más valor.')).toBeInTheDocument())
    await u.click(within(legend).getByRole('button', { name: 'Quitar «Ver por»' }))
    expect(screen.queryByRole('region', { name: /Leyenda/ })).toBeNull()
    expect(attr('a', 'size')).toBe(NODE_SIZE)
  })

  it('crea una vista con una propiedad numérica y la aplica; el nombre repetido se explica', async () => {
    const u = userEvent.setup()
    useViewletStore.setState({ views: [{ name: 'Otra', property: 'riesgo', scale: 'log', size: true, color: true }] })
    render(
      <>
        <ViewletMenu />
        <ViewDialog />
      </>,
    )
    await u.click(screen.getByRole('button', { name: 'Ver por' }))
    await u.click(screen.getByRole('menuitem', { name: 'Nueva vista…' }))
    const dlg = screen.getByRole('dialog', { name: 'Nueva vista' })
    await u.type(within(dlg).getByLabelText('Nombre'), 'Otra')
    expect(within(dlg).getByText('Ya hay una vista con ese nombre')).toBeInTheDocument()
    await u.clear(within(dlg).getByLabelText('Nombre'))
    await u.type(within(dlg).getByLabelText('Nombre'), 'Riesgo')
    expect(within(dlg).getByLabelText('Propiedad numérica')).toHaveValue('riesgo')
    await u.click(within(dlg).getByRole('button', { name: 'Crear y ver' }))
    await waitFor(() => expect(useViewletStore.getState().active).toEqual({ kind: 'view', view: 'Riesgo' }))
    expect(useViewletStore.getState().views.map((v) => v.name)).toEqual(['Otra', 'Riesgo'])
  })
})
