import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { useGraphStore } from '@/features/graph/store'
import { renderApp } from '@/test/utils'
import { fakeServer } from './fakeServer'
import { MachineMenuSection, machineTargets } from './MachineMenuSection'
import { summary } from './testkit'
import { useMachineRuns } from './useMachineRuns'

const types = { 'rastro.SHA256Hash': { ancestors: ['rastro.Hash'] }, 'rastro.Domain': { ancestors: [] } }
const entities = new Map([
  ['h1', { type_id: 'rastro.SHA256Hash' }],
  ['d1', { type_id: 'rastro.Domain' }],
])

beforeEach(() => {
  useGraphStore.setState({ types: types as never, engine: { model: { entities } } as never })
  useMachineRuns.setState({ launching: null })
})
afterEach(() => useGraphStore.setState({ engine: null }))

describe('sección «Machines» del menú', () => {
  it('acepta una entidad por un antepasado de su tipo', () => {
    const typeOf = (id: string) => entities.get(id)?.type_id
    expect(machineTargets({ inputs: ['rastro.Hash'] }, ['h1', 'd1'], typeOf)).toEqual(['h1'])
    expect(machineTargets({ inputs: ['rastro.IPv4Address'] }, ['h1', 'd1'], typeOf)).toEqual([])
  })

  it('lista las aplicables, filtra por la búsqueda y abre el diálogo con las entidades que aplican', async () => {
    fakeServer({
      'GET /api/machines': {
        body: [summary(), summary({ ref: 'core.hash', display_name: 'Reputación de hash', inputs: ['rastro.Hash'] }), summary({ ref: 'core.ip', display_name: 'IP', inputs: ['rastro.IPv4Address'] })],
      },
    })
    const { unmount } = renderApp(<MachineMenuSection ids={['h1', 'd1']} query="" />)
    const items = await screen.findAllByRole('menuitem')
    expect(items.map((i) => i.textContent)).toEqual([expect.stringMatching(/^Huella de dominio.*aplica a 1 de 2/), expect.stringMatching(/^Reputación de hash/)])
    await userEvent.setup().click(items[1]!)
    expect(useMachineRuns.getState().launching).toEqual({ ref: 'core.hash', ids: ['h1'] })
    unmount()
    renderApp(<MachineMenuSection ids={['h1', 'd1']} query="reput" />)
    expect(await screen.findAllByRole('menuitem')).toHaveLength(1)
  })

  it('una no disponible queda marcada y no abre nada', async () => {
    fakeServer({ 'GET /api/machines': { body: [summary({ available: false })] } })
    renderApp(<MachineMenuSection ids={['d1']} query="" />)
    const item = await screen.findByRole('menuitem')
    expect(item).toHaveAttribute('aria-disabled', 'true')
    expect(item).toHaveTextContent('No disponible')
    await userEvent.setup().click(item)
    expect(useMachineRuns.getState().launching).toBeNull()
  })
})
