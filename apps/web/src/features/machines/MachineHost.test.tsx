import { screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { renderApp } from '@/test/utils'
import { fakeServer } from './fakeServer'
import { MachineHost } from './MachineHost'
import { baseRun } from './testkit'
import { machineDeps, useMachineRuns } from './useMachineRuns'

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}
const sockets: { url: string }[] = []

beforeEach(() => {
  machineDeps.socket = (url) => (sockets.push({ url }), { close() {}, onmessage: null, onclose: null }) as unknown as WebSocket
})
afterEach(() => {
  useMachineRuns.getState().bind(null)
  sockets.length = 0
  vi.restoreAllMocks()
})

describe('enlace de un aviso a una ejecución', () => {
  it('?machine_run= muestra esa ejecución y quita el parámetro de la dirección', async () => {
    fakeServer({ 'GET /api/machine-runs/mr1': { body: baseRun({ id: 'mr1', graph_id: 'g1', status: 'running' }) } })
    renderApp(<><MachineHost graphId="g1" me="u1" /><Where /></>, '/cases/c1/graphs/g1?machine_run=mr1&otro=1')
    await waitFor(() => expect(useMachineRuns.getState().view?.run.id).toBe('mr1'))
    expect(screen.getByTestId('where')).toHaveTextContent('/cases/c1/graphs/g1?otro=1')
    expect(sockets[0]!.url).toMatch(/\/api\/ws\/machine-runs\/mr1$/)
  })

  it('una ejecución de otro grafo, o que ya no existe, no se muestra ni rompe', async () => {
    fakeServer({ 'GET /api/machine-runs/mr2': { body: baseRun({ id: 'mr2', graph_id: 'otro' }) }, 'GET /api/machine-runs/mr3': { status: 404, body: { detail: 'not_found' } } })
    const a = renderApp(<><MachineHost graphId="g1" me="u1" /><Where /></>, '/x?machine_run=mr2')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/x'))
    expect(useMachineRuns.getState().view).toBeNull()
    a.unmount()
    renderApp(<><MachineHost graphId="g1" me="u1" /><Where /></>, '/x?machine_run=mr3')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/x$/))
    expect(useMachineRuns.getState().view).toBeNull()
  })
})
