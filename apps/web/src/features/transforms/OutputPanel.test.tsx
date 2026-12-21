import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { OutputPanel } from './OutputPanel'
import { useRuns } from './runs'
import { applyEvent, fromRun } from './runView'

const base = {
  graph_id: 'g1', transform_id: 'core.dns.domain_to_ipv4', transform_version: '1.0.0', limit: 12, created_at: null,
  finished: 0, failed: 0,
}

describe('valor de entrada de cada fila', () => {
  afterEach(() => useRuns.setState({ runs: [] }))
  const job = { id: 'j1', input_entity_id: 'a', status: 'running' as const, cached: false, results: 0, error: null }

  it('una entidad: «transform · valor»; varias: cuántas', () => {
    const one = fromRun({ ...base, id: 'r1', status: 'running', total: 1, jobs: [job] }, 'Dominio del correo', 'prensa@acme.example')
    const many = { ...fromRun({ ...base, id: 'r2', status: 'running', total: 3, jobs: [job] }, 'RDAP del dominio'), inputCount: 3 }
    useRuns.setState({ runs: [one, many] })
    renderApp(<OutputPanel onClose={() => {}} />)
    expect(screen.getByRole('button', { name: /Dominio del correo\W+prensa@acme\.example/ })).toBeInTheDocument()
    expect(screen.getByText('prensa@acme.example')).toHaveClass('font-mono')
    expect(screen.getByRole('button', { name: /RDAP del dominio\W+3 entidades/ })).toBeInTheDocument()
  })

  it('sin valor (la entidad ya no estaba) solo sale el nombre y un snapshot no lo pierde', () => {
    const none = { ...fromRun({ ...base, id: 'r1', status: 'running', total: 1, jobs: [job] }, 'RDAP del dominio'), inputCount: 1 }
    expect(applyEvent(none, { type: 'snapshot', run: { ...base, id: 'r1', status: 'running', total: 1, jobs: [job] } }).input).toBeNull()
    const one = fromRun({ ...base, id: 'r2', status: 'running', total: 1, jobs: [job] }, 'Dominio del correo', 'prensa@acme.example')
    expect(applyEvent(one, { type: 'snapshot', run: { ...base, id: 'r2', status: 'running', total: 1, jobs: [job] } }).input).toBe('prensa@acme.example')
    useRuns.setState({ runs: [none] })
    renderApp(<OutputPanel onClose={() => {}} />)
    expect(screen.getByRole('button', { name: /^RDAP del dominio/ })).toBeInTheDocument()
  })
})

describe('salida de transforms', () => {
  afterEach(() => {
    useRuns.setState({ runs: [] })
    vi.unstubAllGlobals()
  })

  it('vacía explica cómo empezar', () => {
    renderApp(<OutputPanel onClose={() => {}} />)
    expect(screen.getByText(/Selecciona una entidad y usa el botón «Transforms»/)).toBeInTheDocument()
  })

  it('muestra progreso, caché, errores y log, y cancela la que sigue en curso', async () => {
    let done = fromRun({ ...base, id: 'r1', status: 'running', total: 2, jobs: [
      { id: 'j1', input_entity_id: 'a', status: 'running', cached: false, results: 0, error: null },
      { id: 'j2', input_entity_id: 'b', status: 'running', cached: false, results: 0, error: null },
    ] }, 'A Direcciones IPv4')
    done = applyEvent(done, { type: 'job', job_id: 'j1', status: 'done', cached: true, results: 3 })
    done = applyEvent(done, { type: 'job', job_id: 'j2', status: 'error', error: 'crt.sh respondió 502' })
    done = applyEvent(done, { type: 'done', status: 'done', finished: 2, failed: 1 })
    const live = fromRun({ ...base, id: 'r2', status: 'running', total: 1, jobs: [
      { id: 'j3', input_entity_id: 'a', status: 'running', cached: false, results: 0, error: null },
    ] }, 'RDAP del dominio')
    useRuns.setState({ runs: [live, done] })
    const fetch = mockFetch(() => ({ status: 202, body: { status: 'cancelled' } }))
    const u = userEvent.setup()
    renderApp(<OutputPanel onClose={() => {}} />)
    expect(screen.getByText('1 de caché')).toBeInTheDocument()
    expect(screen.getByText('1 con error')).toBeInTheDocument()
    expect(screen.getByText('3 resultados')).toBeInTheDocument()
    expect(screen.getByText('crt.sh respondió 502')).toBeInTheDocument() // con error, el log se abre solo
    expect(screen.getAllByRole('progressbar')[1]).toHaveAttribute('aria-valuenow', '2')
    await u.click(screen.getByRole('button', { name: 'Cancelar ejecución: RDAP del dominio' }))
    expect(String(fetch.mock.calls[0]![0])).toBe('/api/runs/r2/cancel')
    expect(useRuns.getState().runs[0]!.status).toBe('cancelled')
    await u.click(screen.getByRole('button', { name: 'Quitar A Direcciones IPv4 de la lista' }))
    expect(useRuns.getState().runs.map((r) => r.id)).toEqual(['r2'])
  })
})
