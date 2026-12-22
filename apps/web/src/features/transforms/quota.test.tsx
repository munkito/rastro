import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { renderApp } from '@/test/utils'
import type { TransformInfo } from './api'
import { OutputPanel } from './OutputPanel'
import { TransformLegend, TransformMarks } from './TransformMarks'
import { useRuns } from './runs'
import { applyEvent, fromRun } from './runView'

const run = {
  id: 'r1', graph_id: 'g', transform_id: 'infra.shodan.x', transform_version: '1', status: 'running' as const, limit: 12, total: 1, finished: 0, failed: 0, created_at: null,
  jobs: [{ id: 'j1', input_entity_id: 'a', status: 'running' as const, cached: false, results: 0, error: null }],
}

describe('error source_quota en el panel de salida', () => {
  afterEach(() => useRuns.setState({ runs: [] }))

  it('guarda código y espera del job y pinta una línea de aviso con reloj, no de error', () => {
    const v = applyEvent(fromRun(run, 'Hosts de Shodan'), { type: 'job', job_id: 'j1', status: 'error', error: 'cuota agotada en shodan; vuelve a probar en 5 min', error_code: 'source_quota', retry_after: 300 })
    expect(v.jobs.j1).toMatchObject({ error_code: 'source_quota', retry_after: 300 })
    expect(v.logs[0]).toMatchObject({ level: 'warning', quota: { retryAfter: 300 } })
    useRuns.setState({ runs: [{ ...v, status: 'error' }] })
    renderApp(<OutputPanel onClose={() => {}} />)
    const line = screen.getByText('cuota agotada en shodan; vuelve a probar en 5 min').closest('li')!
    expect(line).toHaveClass('text-warn')
    expect(line).toHaveAttribute('data-retry-after', '300')
    expect(line.querySelector('svg')).not.toBeNull()
  })

  it('sin tiempo conocido sigue siendo aviso, y otro error de job sigue siendo error', () => {
    const q = applyEvent(fromRun(run, 'x'), { type: 'job', job_id: 'j1', status: 'error', error: 'cuota agotada en X; vuelve a probar mañana', error_code: 'source_quota', retry_after: null })
    expect(q.logs[0]?.quota).toEqual({ retryAfter: null })
    const other = applyEvent(fromRun(run, 'x'), { type: 'job', job_id: 'j1', status: 'error', error: 'boom', error_code: null })
    expect(other.logs[0]).toMatchObject({ level: 'error' })
    expect(other.logs[0]?.quota).toBeUndefined()
  })
})

const tr = (over: Partial<TransformInfo>): TransformInfo => ({
  id: 'registries.sec.x', version: '1', display_name: 'SEC', description: '', set: 'registries', source: 'sec', inputs: ['domain'], outputs: [], settings: {},
  personal_data: false, active: false, disclaimer: null, disclaimer_accepted: true, requires_api_key: null, applies_to: ['domain'],
  quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over,
})

describe('transform que exige RASTRO_CONTACT_EMAIL', () => {
  it('avisa en su marca y en la leyenda solo si falta', () => {
    const { container, rerender } = render(<TransformMarks tr={tr({ contact_email_required: true, contact_email_missing: true })} />)
    expect(screen.getAllByText(/Falta RASTRO_CONTACT_EMAIL/).length).toBeGreaterThan(0)
    rerender(<TransformMarks tr={tr({ contact_email_required: true, contact_email_missing: false })} />)
    expect(container.textContent).toBe('')
    render(<TransformLegend list={[tr({ contact_email_required: true, contact_email_missing: true })]} />)
    expect(screen.getByRole('list')).toHaveTextContent(/RASTRO_CONTACT_EMAIL/)
  })
})
