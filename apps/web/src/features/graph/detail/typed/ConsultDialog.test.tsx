import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { sockets, useRuns } from '../../../transforms/runs'
import { entity } from '../../sync/testkit'
import type { ConsultInfo } from './consult'
import { ConsultDialog } from './ConsultDialog'

const T = (id: string, name: string, over: Partial<ConsultInfo> = {}): ConsultInfo =>
  ({ id, version: '1', display_name: name, description: '', set: 's', source: name.split(' ')[0], inputs: ['rastro.Domain'], outputs: [],
    settings: {}, personal_data: false, active: false, disclaimer: null, disclaimer_accepted: false, requires_api_key: null,
    applies_to: ['rastro.Domain'], quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over }) as ConsultInfo

const LIST = [
  T('core.rdap.domain', 'RDAP dominio'),
  T('threatintel.vt.domain', 'VirusTotal dominio', { requires_api_key: 'virustotal', has_api_key: true, quota: { daily: 500, monthly: null, used: { day: 20, month: 0 } } }),
  T('webtech.scan.domain', 'Escáner web', { active: true, disclaimer: 'Contacta con el servidor.' }),
  T('people.x.domain', 'Personas dominio', { personal_data: true }),
  T('exposure.shodan.domain', 'Shodan dominio', { requires_api_key: 'shodan', has_api_key: false }),
]
const FROM = LIST.map((t) => t.id)
const e = entity('d', { type_id: 'rastro.Domain', value: 'ex.com' })

function server() {
  const runs: unknown[] = []
  const fn = mockFetch((url, init) => {
    if (url.includes('/api/transforms')) return { body: LIST }
    if (url.endsWith('/graphs/g1/runs') && init.method === 'POST') {
      const body = JSON.parse(String(init.body))
      runs.push(body)
      return { status: 201, body: { id: 'r' + runs.length, graph_id: 'g1', transform_id: body.transform_id, transform_version: '1', status: 'queued', limit: 12, total: 1, finished: 0, failed: 0, created_at: null, jobs: [] } }
    }
    return { status: 404 }
  })
  return { fn, runs }
}

describe('«Consultar esta entidad» (F6c-02)', () => {
  it('tras un fallo, reintentar solo lanza los que fallaron', async () => {
    const runs: string[] = []
    let fail = true
    mockFetch((url, init) => {
      if (url.includes('/api/transforms')) return { body: LIST.slice(0, 2) }
      const body = JSON.parse(String(init.body)) as { transform_id: string }
      runs.push(body.transform_id)
      if (body.transform_id === 'threatintel.vt.domain' && fail) return { status: 500, body: { detail: 'x' } }
      return { status: 201, body: { id: 'r', graph_id: 'g1', transform_id: body.transform_id, transform_version: '1', status: 'queued', limit: 12, total: 1, finished: 0, failed: 0, created_at: null, jobs: [] } }
    })
    const onClose = vi.fn()
    renderApp(<ConsultDialog entity={e} from={FROM} onClose={onClose} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Consultar (2)' }))
    await screen.findByText(/VirusTotal dominio:/)
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Consultar (1)' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(runs).toEqual(['core.rdap.domain', 'threatintel.vt.domain', 'threatintel.vt.domain'])
  })

  beforeEach(() => {
    sockets.make = () => ({ close() {}, set onmessage(_: unknown) {}, set onclose(_: unknown) {} }) as unknown as WebSocket
    useRuns.getState().bind('g1')
  })
  afterEach(() => {
    useRuns.getState().bind('')
    vi.unstubAllGlobals()
  })

  it('lista cuota, activo, personales y bloqueados; preselecciona lo seguro', async () => {
    server()
    renderApp(<ConsultDialog entity={e} from={FROM} onClose={() => {}} />)
    expect(await screen.findByText(/gasta cuota de VirusTotal · quedan 480 hoy/)).toBeInTheDocument()
    expect(screen.getByLabelText(/RDAP dominio/)).toBeChecked()
    expect(screen.getByLabelText(/Personas dominio/)).not.toBeChecked()
    expect(screen.getByLabelText(/Shodan dominio/)).toBeDisabled()
    expect(screen.getByText('Sin clave: añádela en el asistente de claves.')).toBeInTheDocument()
    // el escáner es activo y está marcado: aviso arriba y condiciones que aceptar
    expect(screen.getByText(/Alguna de las marcadas es activa/)).toBeInTheDocument()
    expect(screen.getByText('Contacta con el servidor.')).toBeInTheDocument()
  })

  it('Cancelar no lanza nada', async () => {
    const { runs } = server()
    const onClose = vi.fn()
    renderApp(<ConsultDialog entity={e} from={FROM} onClose={onClose} />)
    await screen.findByText(/RDAP dominio/)
    await userEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(onClose).toHaveBeenCalled()
    expect(runs).toHaveLength(0)
  })

  it('sin aceptar las condiciones no lanza; aceptadas, una ejecución por transform marcado', async () => {
    const { runs } = server()
    const onClose = vi.fn()
    renderApp(<ConsultDialog entity={e} from={FROM} onClose={onClose} />)
    const go = await screen.findByRole('button', { name: 'Consultar (3)' })
    expect(go).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(go)
    expect(runs).toHaveLength(0)
    await userEvent.click(screen.getByLabelText('Acepto las condiciones de las fuentes marcadas.'))
    await userEvent.click(go)
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(runs.map((r) => (r as { transform_id: string }).transform_id).sort()).toEqual(['core.rdap.domain', 'threatintel.vt.domain', 'webtech.scan.domain'])
    expect(runs.every((r) => (r as { entity_ids: string[] }).entity_ids.join() === 'd')).toBe(true)
    const scan = runs.find((r) => (r as { transform_id: string }).transform_id === 'webtech.scan.domain') as { disclaimer_accepted?: boolean }
    expect(scan.disclaimer_accepted).toBe(true)
    const rdap = runs.find((r) => (r as { transform_id: string }).transform_id === 'core.rdap.domain') as { disclaimer_accepted?: boolean }
    expect(rdap.disclaimer_accepted).toBeUndefined()
  })

  it('quitar el activo quita su aviso; marcar el de datos personales lo añade', async () => {
    server()
    renderApp(<ConsultDialog entity={e} from={FROM} onClose={() => {}} />)
    await userEvent.click(await screen.findByLabelText(/Escáner web/))
    expect(screen.queryByText(/Alguna de las marcadas es activa/)).toBeNull()
    await userEvent.click(screen.getByLabelText(/Personas dominio/))
    expect(screen.getByRole('button', { name: 'Consultar (3)' })).not.toHaveAttribute('aria-disabled')
  })
})
