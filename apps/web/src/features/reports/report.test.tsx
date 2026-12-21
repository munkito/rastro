import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '@/i18n'
import { ApiError } from '@/lib/api'
import { mockFetch, renderApp } from '@/test/utils'
import { exportErrorText } from '../importexport/importError'
import { useImportExport } from '../importexport/store'
import { ReportDialog, REPORT_MAX_ENTITIES } from './ReportDialog'
import { frameWithinPixels, REPORT_MAX_PIXELS, ReportFailed, runReport } from './runReport'

const t = i18n.t.bind(i18n)
let saved: string[]
beforeEach(() => {
  saved = []
  useImportExport.setState({ exporting: false, exportError: null, exportDone: null, exportLabel: null })
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download)
  })
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('diálogo del informe', () => {
  it('por defecto: PDF del grafo, en el idioma de la interfaz, Confidencial y con imagen', async () => {
    const onGenerate = vi.fn()
    renderApp(<ReportDialog open selected={0} total={12} onClose={() => undefined} onGenerate={onGenerate} />)
    expect(screen.getByRole('radio', { name: /La selección/ })).toBeDisabled()
    expect(screen.getByRole('radio', { name: 'Confidencial' })).toBeChecked()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Generar' }))
    expect(onGenerate).toHaveBeenCalledWith({ format: 'core.pdf', scope: 'graph', lang: 'es', classification: 'confidential', image: true })
  })

  it('con selección se puede elegir, y también Word, inglés y sin marca', async () => {
    const onGenerate = vi.fn()
    renderApp(<ReportDialog open selected={3} total={12} onClose={() => undefined} onGenerate={onGenerate} />)
    const u = userEvent.setup()
    await u.click(screen.getByRole('radio', { name: 'La selección (3 entidades, con sus enlaces entre sí)' }))
    await u.click(screen.getByRole('radio', { name: 'Word (DOCX)' }))
    await u.click(screen.getByRole('radio', { name: 'English' }))
    await u.click(screen.getByRole('radio', { name: 'Ninguna' }))
    await u.click(screen.getByRole('checkbox', { name: 'Incluir la imagen del grafo' }))
    await u.click(screen.getByRole('button', { name: 'Generar' }))
    expect(onGenerate).toHaveBeenCalledWith({ format: 'core.docx', scope: 'selection', lang: 'en', classification: 'none', image: false })
  })

  it(`con más de ${REPORT_MAX_ENTITIES} entidades no deja generar y propone una selección o CSV`, async () => {
    const onGenerate = vi.fn()
    renderApp(<ReportDialog open selected={0} total={REPORT_MAX_ENTITIES + 1} onClose={() => undefined} onGenerate={onGenerate} />)
    expect(screen.getByRole('alert')).toHaveTextContent(/Selecciona una parte del grafo o expórtalo como CSV/)
    expect(screen.getByRole('button', { name: 'Generar' })).toBeDisabled()
  })
})

describe('generar el informe', () => {
  it('pide, espera al worker y descarga una vez con el nombre del servidor', async () => {
    let polls = 0
    const f = mockFetch(() => ({ body: {} }))
    f.mockImplementation(async (url: string | URL | Request, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/file')) return new Response('%PDF-1.7', { status: 200, headers: { 'Content-Disposition': 'attachment; filename="caso.pdf"' } })
      if (u.endsWith('/reports')) return new Response(JSON.stringify({ id: 'r1', status: 'queued', progress: 0, error: null }), { status: 202, headers: { 'Content-Type': 'application/json' } })
      void init
      polls++
      return new Response(JSON.stringify({ id: 'r1', status: polls < 2 ? 'running' : 'done', progress: 100, error: null }), { headers: { 'Content-Type': 'application/json' } })
    })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const p = runReport('g1', { format: 'core.pdf', scope: 'selection', lang: 'es', classification: 'internal', image: false }, { selection: ['e1', 'e2'], types: [], t })
    expect(useImportExport.getState().exportLabel).toBe('Generando el informe…')
    await vi.runAllTimersAsync()
    await p
    const body = JSON.parse(String(f.mock.calls[0]![1]!.body))
    expect(body).toEqual({ format: 'core.pdf', scope: 'selection', lang: 'es', classification: 'internal', entity_ids: ['e1', 'e2'] })
    expect(saved).toEqual(['caso.pdf'])
    expect(useImportExport.getState()).toMatchObject({ exporting: false, exportDone: 'caso.pdf', exportLabel: null })
  })

  it('si el worker falla, enseña su motivo y no descarga', async () => {
    mockFetch((url) => (url.endsWith('/reports') ? { status: 202, body: { id: 'r1', status: 'error', progress: 0, error: 'El caso ya no tiene base jurídica válida' } } : { body: {} }))
    await runReport('g1', { format: 'core.pdf', scope: 'graph', lang: 'es', classification: 'none', image: false }, { selection: [], types: [], t })
    expect(saved).toEqual([])
    expect(exportErrorText(t, useImportExport.getState().exportError)).toBe('El caso ya no tiene base jurídica válida')
  })

  it('los errores de la API se explican en claro', () => {
    expect(exportErrorText(t, new ApiError(422, 'too_many_entities', [], { detail: 'too_many_entities', info: { entities: 2500, max: 2000 } }))).toMatch(/2500 entidades.*2000.*CSV/)
    expect(exportErrorText(t, new ApiError(409, 'report_running'))).toMatch(/otro informe/)
    expect(exportErrorText(t, new ApiError(403, 'legal_basis_required'))).toMatch(/base jurídica/)
    expect(exportErrorText(t, new ApiError(422, 'bad_image'))).toMatch(/sin imagen/)
  })

  it('report_too_large del worker se explica con el máximo y sin él si falta', () => {
    expect(exportErrorText(t, new ReportFailed('report_too_large: el informe supera 64 MiB'))).toMatch(/demasiado.*máximo 64 MiB.*CSV/)
    const sinMax = exportErrorText(t, new ReportFailed('report_too_large'))
    expect(sinMax).toMatch(/demasiado.*CSV/)
    expect(sinMax).not.toMatch(/MiB|\{\{/)
  })
})

describe('imagen del informe', () => {
  const node = (id: string, x: number, y: number) => ({ id, x, y, r: 6, color: '#336699', label: '', icon: '', opacity: 1 })

  it('un grafo enorme se reduce hasta caber en el tope de píxeles del servidor', () => {
    const raw = { nodes: [node('a', 0, 0), node('b', 7900, 7900)], edges: [], legend: [] }
    const opts = { scope: 'graph' as const, viewport: { width: 800, height: 600 }, scale: 1, theme: 'light' as const, labels: false }
    const s = frameWithinPixels(raw, opts)
    expect(s.width * s.height).toBeLessThanOrEqual(REPORT_MAX_PIXELS)
    expect(s.width * s.height).toBeGreaterThan(REPORT_MAX_PIXELS * 0.9)
  })

  it('uno pequeño queda como estaba', () => {
    const raw = { nodes: [node('a', 0, 0), node('b', 300, 200)], edges: [], legend: [] }
    const s = frameWithinPixels(raw, { scope: 'graph', viewport: { width: 800, height: 600 }, scale: 1, theme: 'light', labels: false })
    expect(s.k).toBe(1)
  })
})
