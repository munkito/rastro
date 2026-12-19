import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as apiMod from '@/lib/api'
import { useViewStore } from '../analysis/viewStore'
import { useGraphStore } from '../graph/store'
import { FakeServer } from '../graph/sync/fakeServer'
import { entity } from '../graph/sync/testkit'
import type { Link } from '../graph/sync/types'
import { TYPES } from '../graph/testTypes'
import { CollectionPanel } from './CollectionPanel'
import { isCollectionId } from './layer'
import { openCollection, recomputeCollections, regroupAll, resetCollections, ungroupAll, ungroupSome, useCollections } from './store'

const L = (id: string, s: string, t: string): Link => ({
  id,
  source_id: s,
  target_id: t,
  label: '',
  properties: {},
  direction: 'forward',
  style: 'solid',
  thickness: 1,
  color: null,
  count: 1,
})
const st = () => useGraphStore.getState()
const cols = () => useCollections.getState().cols
const N = 30

let puts: unknown[] = []
beforeEach(async () => {
  puts = []
  vi.spyOn(apiMod, 'api').mockImplementation(async (_p: string, o: { method?: string; body?: unknown } = {}) => {
    if (o.method === 'PUT') puts.push(o.body)
    return { data: {} } as never
  })
  useViewStore.getState().reset()
  const server = new FakeServer()
  const ents = [entity('h', { value: 'example.com' })]
  const links: Link[] = []
  for (let i = 0; i < N; i++) {
    ents.push(entity(`ip${i}`, { type_id: 'rastro.IPv4Address', value: `192.0.2.${i}`, x: i * 10, y: 100 }))
    links.push(L(`fx${i}`, 'h', `ip${i}`))
  }
  server.seed(ents, links)
  await st().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
  useCollections.setState({ graphId: 'g1' })
  recomputeCollections()
})
afterEach(() => {
  resetCollections()
  st().close()
  vi.restoreAllMocks()
})

describe('colecciones en el grafo abierto', () => {
  it('30 IP colgando del mismo dominio forman una colección con nodo cuadrado y contador', () => {
    expect(cols()).toHaveLength(1)
    const k = cols()[0]!.key
    expect(st().graph.getNodeAttributes(k)).toMatchObject({ shape: 'square', label: '30 × Dirección IPv4' })
    expect(useCollections.getState().applied.members.size).toBe(N)
  })

  it('seleccionar un miembro (buscar, filtrar…) lo saca y lo dice; el nodo de colección no se selecciona', () => {
    st().select(['ip3', cols()[0]!.key])
    expect(st().selection).toEqual(['ip3'])
    recomputeCollections()
    expect(cols()[0]!.members).not.toContain('ip3')
    expect(st().notice).toMatchObject({ code: 'collection_opened', count: 1 })
  })

  it('lo oculto y lo fijado no se agrupa', () => {
    useViewStore.setState({ hidden: new Set(['ip0', 'ip1']) })
    st().select(['ip2'])
    st().togglePin()
    st().select([])
    recomputeCollections()
    expect(cols()[0]!.members).toHaveLength(N - 3)
  })

  it('desagrupar del todo y en parte se recuerda en las preferencias; reagrupar lo deshace', async () => {
    const k = cols()[0]!.key
    ungroupSome(['ip0', 'ip1'])
    expect(cols()[0]!.members).toHaveLength(N - 2)
    ungroupAll(k)
    expect(cols()).toEqual([])
    expect(st().graph.nodes().filter(isCollectionId)).toEqual([])
    await new Promise((r) => setTimeout(r, 700))
    expect(puts.at(-1)).toMatchObject({ collections: { threshold: 25, ungrouped: ['e:ip0', 'e:ip1', k] } })
    regroupAll()
    expect(cols()[0]!.members).toHaveLength(N)
  })
})

describe('colecciones con el grafo que cambia', () => {
  const settle = () => new Promise((r) => setTimeout(r, 50))
  it('una entidad nueva con los mismos vecinos entra en su colección; deshacer y rehacer la sacan y la vuelven a meter', async () => {
    const tmp = st().create('rastro.IPv4Address', 0, 300)!
    await settle()
    const id = st().selection[0] ?? tmp
    st().linkBetween('h', id)
    st().select([])
    await settle()
    recomputeCollections()
    expect(cols()[0]!.members).toHaveLength(N + 1)
    st().undo()
    await settle()
    recomputeCollections()
    expect(cols()[0]!.members).toHaveLength(N)
    st().redo()
    await settle()
    recomputeCollections()
    expect(cols()[0]!.members).toHaveLength(N + 1)
  })

  it('un miembro que cambia de vecinos sale de la colección', async () => {
    st().linkBetween('ip5', 'ip6')
    await settle()
    recomputeCollections()
    expect(cols()[0]!.members).toHaveLength(N - 2)
  })
})

describe('panel de la colección', () => {
  it('lista los miembros, saca los elegidos y desagrupa', async () => {
    const u = userEvent.setup()
    openCollection(cols()[0]!.key)
    render(<CollectionPanel />)
    expect(screen.getByRole('heading', { name: /^30 × Dirección IPv4/ })).toBeInTheDocument()
    await u.type(screen.getByLabelText('Filtrar miembros'), '192.0.2.7')
    const list = screen.getByRole('list')
    expect(within(list).getAllByRole('checkbox')).toHaveLength(1)
    expect(screen.getByRole('status')).toHaveTextContent('1 de 30.')
    await u.click(within(list).getByRole('checkbox'))
    await u.click(screen.getByRole('button', { name: 'Sacar del grupo (1)' }))
    expect(cols()[0]!.members).not.toContain('ip7')
    await u.clear(screen.getByLabelText('Filtrar miembros'))
    await u.type(screen.getByLabelText('Filtrar miembros'), 'nada')
    expect(screen.getByRole('status')).toHaveTextContent('Ningún miembro coincide con «nada».')
    // el umbral fuera de rango no se aplica y lo dice
    await u.click(screen.getByText('Ajustes de agrupación'))
    await u.clear(screen.getByLabelText('Mínimo de entidades iguales'))
    await u.type(screen.getByLabelText('Mínimo de entidades iguales'), '2')
    await u.click(screen.getByRole('button', { name: 'Aplicar' }))
    expect(screen.getByText('Escribe un número entero de 5 a 500.')).toBeInTheDocument()
    expect(useCollections.getState().threshold).toBe(25)
    await u.click(screen.getByRole('button', { name: 'Desagrupar todo' }))
    expect(cols()).toEqual([])
    expect(useCollections.getState().open).toBeNull()
  })

  it('«Seleccionar y sacar del grupo» selecciona a los miembros y cierra el panel', async () => {
    const u = userEvent.setup()
    openCollection(cols()[0]!.key)
    render(<CollectionPanel />)
    await u.click(screen.getByRole('button', { name: 'Seleccionar y sacar del grupo' }))
    expect(st().selection).toHaveLength(N)
    expect(useCollections.getState().open).toBeNull()
  })
})
