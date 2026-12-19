import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Graph from 'graphology'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '@/i18n'
import type { EntityType } from '@/lib/catalog.generated'
import { mockFetch, renderApp } from '@/test/utils'
import { setActiveSigma } from '../graph/activeSigma'
import type { GraphSigma } from '../graph/sigmaConfig'
import { useImportExport } from '../importexport/store'
import { runImageExport, SVG_MAX_NODES } from './exportImage'
import { ImageDialog } from './ImageDialog'
import { typeLegend } from './legend'

/** Un sigma de mentira: la cámara de reposo y una entidad oculta. */
function fakeSigma(): GraphSigma {
  const g = new Graph({ type: 'directed', multi: true })
  g.addNode('a', { x: 0, y: 0, label: 'a.com', image: '' })
  g.addNode('b', { x: 100, y: 50, label: 'b.com', image: '' })
  g.addNode('h', { x: 50, y: 50, label: 'oculta', image: '' })
  g.addEdgeWithKey('e1', 'a', 'b', { head: 'arrow', tail: 'none' })
  g.addEdgeWithKey('e2', 'a', 'h', { head: 'none', tail: 'none' })
  const shown = (id: string) => id !== 'h'
  return {
    getGraph: () => g,
    getNodeDisplayData: (id: string) => ({ size: 12, color: '#3b82f6', label: g.getNodeAttribute(id, 'label'), opacity: 1, visibility: shown(id) ? 'visible' : 'hidden' }),
    getEdgeDisplayData: () => ({ size: 1, color: '#888888', visibility: 'visible' }),
    graphToViewport: (p: { x: number; y: number }) => ({ x: p.x + 400, y: 300 - p.y }),
    scaleSize: (s: number) => s,
    getCamera: () => ({ getState: () => ({ x: 0.5, y: 0.5, ratio: 1, angle: 0 }) }),
    getDimensions: () => ({ width: 800, height: 600 }),
  } as unknown as GraphSigma
}

let saved: { name: string; href: string }[]
let blobs: Blob[]
beforeEach(() => {
  saved = []
  blobs = []
  useImportExport.setState({ exporting: false, exportError: null, exportDone: null })
  URL.createObjectURL = vi.fn((b: Blob) => (blobs.push(b), 'blob:x'))
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push({ name: this.download, href: this.href })
  })
  setActiveSigma(fakeSigma())
})
afterEach(() => {
  setActiveSigma(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const t = i18n.t.bind(i18n)
const opts = { format: 'svg' as const, scope: 'graph' as const, legend: false, theme: 'light' as const }

describe('exportar imagen', () => {
  it('anuncia la imagen a la API y descarga un SVG sin lo oculto', async () => {
    const f = mockFetch(() => ({ status: 201, body: { ok: true } }))
    await runImageExport('g1', opts, { types: [], lang: 'es', t })
    const [url, init] = f.mock.calls[0]!
    expect(String(url)).toBe('/api/graphs/g1/image-exports')
    expect(JSON.parse(String(init!.body))).toEqual({ format: 'svg', scope: 'graph', entities: 2, legend: false })
    expect(saved).toHaveLength(1)
    expect(saved[0]!.name).toMatch(/^rastro-grafo-\d{8}\.svg$/)
    const svg = await blobs[0]!.text()
    expect(svg).toContain('a.com')
    expect(svg).not.toContain('oculta')
    expect(useImportExport.getState().exportDone).toBe(saved[0]!.name)
  })

  it('si el anuncio falla, no se descarga nada (F4b-03)', async () => {
    mockFetch(() => ({ status: 403, body: { detail: 'forbidden' } }))
    await runImageExport('g1', opts, { types: [], lang: 'es', t })
    expect(saved).toEqual([])
    expect(useImportExport.getState().exportError).not.toBeNull()
  })

  it('sin lienzo abierto da error y no llama a la API', async () => {
    setActiveSigma(null)
    const f = mockFetch(() => ({ body: {} }))
    await runImageExport('g1', opts, { types: [], lang: 'es', t })
    expect(f).not.toHaveBeenCalled()
    expect(saved).toEqual([])
  })
})

describe('diálogo de imagen', () => {
  it('manda lo elegido; por defecto, PNG del grafo entero con fondo claro', async () => {
    const onExport = vi.fn()
    renderApp(<ImageDialog open visible={10} onClose={() => undefined} onExport={onExport} />)
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: 'Exportar' }))
    expect(onExport).toHaveBeenCalledWith({ format: 'png', scope: 'graph', legend: false, theme: 'light' })
    await u.click(screen.getByRole('radio', { name: 'SVG (vectorial)' }))
    await u.click(screen.getByRole('radio', { name: 'Lo que se ve ahora' }))
    await u.click(screen.getByRole('checkbox', { name: 'Añadir leyenda' }))
    await u.click(screen.getByRole('button', { name: 'Exportar' }))
    await waitFor(() => expect(onExport).toHaveBeenLastCalledWith({ format: 'svg', scope: 'view', legend: true, theme: 'light' }))
  })

  it(`con más de ${SVG_MAX_NODES} entidades visibles el SVG no se puede elegir y se explica`, () => {
    renderApp(<ImageDialog open visible={SVG_MAX_NODES + 1} onClose={() => undefined} onExport={() => undefined} />)
    expect(screen.getByRole('radio', { name: 'SVG (vectorial)' })).toBeDisabled()
    expect(screen.getByText(/Saldrá en PNG/)).toBeInTheDocument()
  })
})

describe('leyenda por tipos', () => {
  it('cuenta los tipos presentes de más a menos, con el color de su categoría', () => {
    const types = [
      { id: 'rastro.Domain', display_name: 'Dominio', display_name_en: 'Domain', category: 'infrastructure' },
      { id: 'rastro.CVE', display_name: 'Vulnerabilidad', display_name_en: 'CVE', category: 'security' },
    ] as unknown as EntityType[]
    const items = typeLegend(['rastro.CVE', 'rastro.Domain', 'rastro.Domain', 'x.Raro'], types, 'es', t)
    expect(items).toEqual([
      { color: '#3b82f6', label: 'Dominio · 2' },
      { color: '#ef4444', label: 'Vulnerabilidad · 1' },
      { color: '#7d8796', label: 'x.Raro · 1' },
    ])
  })
})
