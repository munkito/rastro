import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { CATALOG } from './testCatalog'
import { ImportDialog } from './ImportDialog'
import type { ImportJob, ImportPreview } from './types'

const job = (over: Partial<ImportJob> = {}): ImportJob => ({
  id: 'i1',
  graph_id: 'g1',
  format: 'core.table',
  filename: 'datos.csv',
  size: 10,
  status: 'queued',
  progress: 0,
  summary: {},
  error: null,
  seq_from: null,
  seq_to: null,
  created_at: '',
  ...over,
})
const table: ImportPreview = { columns: ['dominio'], rows: [['a.com']], sheets: [], sheet: null, total_rows: null, types_found: {}, suggested: {} }

type Reply = { status?: number; body?: unknown }
interface Call {
  url: string
  method: string
  body: unknown
  contentType: string | undefined
  csrf: string | undefined
}

/** fetch guionizado: cada ruta devuelve su respuesta (o una lista que se va consumiendo). */
function server(routes: Record<string, Reply | Reply[] | ((c: Call) => Reply)>) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const h = (init.headers ?? {}) as Record<string, string>
      const c: Call = { url, method: init.method ?? 'GET', body: init.body, contentType: h['Content-Type'], csrf: h['X-Rastro-CSRF'] }
      calls.push(c)
      const key = Object.keys(routes).find((k) => `${c.method} ${url.split('?')[0]}`.endsWith(k))
      let r: Reply = { status: 404, body: { detail: 'not_found' } }
      if (url.endsWith('/catalog/entity-types')) r = { body: CATALOG }
      else if (url.includes('/import-templates')) r = { body: [] }
      else if (key) {
        const v = routes[key]!
        r = typeof v === 'function' ? v(c) : Array.isArray(v) ? (v.length > 1 ? v.shift()! : v[0]!) : v
      }
      return new Response(r.status === 204 ? null : JSON.stringify(r.body ?? {}), { status: r.status ?? 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
  return calls
}

function open(props: Partial<React.ComponentProps<typeof ImportDialog>> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onClose = vi.fn()
  const onFinished = vi.fn().mockResolvedValue(true)
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ImportDialog open graphId="g1" onClose={onClose} onFinished={onFinished} {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { onClose, onFinished }
}

const file = (name = 'datos.csv') => new File(['dominio\na.com\n'], name, { type: 'text/csv' })
const pickFile = (f = file()) => userEvent.setup({ applyAccept: false }).upload(screen.getByLabelText('Fichero que importar'), f)

afterEach(() => vi.useRealTimers())

describe('subir el fichero', () => {
  it('lo envía en crudo con el nombre en la query y la cabecera CSRF', async () => {
    const calls = server({ 'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ format: 'core.rastro' }), preview: null } } })
    open()
    const f = file('mi caso.rastro')
    await pickFile(f)
    await waitFor(() => expect(calls.some((c) => c.url.includes('/imports'))).toBe(true))
    const up = calls.find((c) => c.method === 'POST')!
    expect(up.url).toBe('/api/graphs/g1/imports?filename=mi+caso.rastro')
    expect(up.body).toBe(f)
    expect(up.contentType).toBe('application/octet-stream')
    expect(up.csrf).toBe('1')
    expect(await screen.findByRole('progressbar', { name: 'Progreso de la importación' })).toBeInTheDocument()
  })

  it.each([
    [409, 'import_running', 'Ya hay otra importación en marcha en este grafo.'],
    [413, 'file_too_large', 'El fichero es demasiado grande (el máximo es 50 MB).'],
    [415, 'unsupported_format', 'Este formato no se puede importar.'],
    [403, 'legal_basis_required', 'una base jurídica válida'],
  ])('error %i: texto claro y se puede elegir otro fichero', async (status, detail, text) => {
    server({ 'POST /api/graphs/g1/imports': { status, body: { detail, info: 'id-de-otra-importacion' } } })
    open()
    await pickFile()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(alert).not.toHaveTextContent('id-de-otra-importacion')
    expect(screen.getByRole('button', { name: 'Elegir fichero' })).toBeInTheDocument()
  })

  it('422: añade el motivo que da la API', async () => {
    server({ 'POST /api/graphs/g1/imports': { status: 422, body: { detail: 'zip_bomb', info: 'El ZIP se expande demasiado.' } } })
    open()
    await pickFile()
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo leer el fichero. Revisa que no esté vacío ni dañado. El ZIP se expande demasiado.')
  })

  it('sube solo el fichero recibido (importar en un grafo nuevo)', async () => {
    const calls = server({ 'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'awaiting_mapping' }), preview: table } } })
    open({ initialFile: file() })
    expect(await screen.findByText('Cómo leer «datos.csv»')).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })
})

describe('mapeo, progreso y resumen', () => {
  async function importTable() {
    const u = userEvent.setup()
    await u.selectOptions(await screen.findByRole('combobox', { name: 'Qué es la columna dominio' }), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna dominio' }), 'rastro.Domain')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
  }

  it('envía el mapeo a /start, sondea cada segundo y al terminar muestra el resumen y llama a onFinished una vez', async () => {
    const done = job({
      status: 'done',
      progress: 100,
      seq_from: 5,
      seq_to: 9,
      summary: {
        entities_created: 3,
        entities_merged: 1,
        links_created: 2,
        links_merged: 0,
        skipped_count: 2,
        skipped: [
          { row: 4, reason: 'valor no válido' },
          { row: 9, reason: 'vacío' },
        ],
        warnings: ['Columna sin nombre'],
        evidences_kept: 0,
        evidences_dropped: 4,
      },
    })
    const calls = server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'awaiting_mapping' }), preview: table } },
      'POST /api/imports/i1/start': { status: 202, body: {} },
      'GET /api/imports/i1': [{ body: job({ status: 'running', progress: 40 }) }, { body: done }],
    })
    const { onFinished } = open({ initialFile: file() })
    await importTable()
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/start'))).toBe(true))
    const start = calls.find((c) => c.url.endsWith('/start'))!
    expect(JSON.parse(String(start.body))).toEqual({ mapping: { header: true, columns: [{ index: 0, role: 'entity', type_id: 'rastro.Domain' }], links: [] } })
    expect(start.csrf).toBe('1')

    const bar = await screen.findByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '0')
    await waitFor(() => expect(bar).toHaveAttribute('aria-valuenow', '40'), { timeout: 3000 })
    expect(onFinished).not.toHaveBeenCalled()

    expect(await screen.findByText('Importación terminada', undefined, { timeout: 3000 })).toBeInTheDocument()
    expect(onFinished).toHaveBeenCalledTimes(1)
    expect(onFinished).toHaveBeenCalledWith(expect.objectContaining({ seq_from: 5, seq_to: 9 }))
    const dl = screen.getByText('Entidades nuevas').closest('dl')!
    expect(within(dl).getByText('Entidades nuevas').nextSibling).toHaveTextContent('3')
    expect(within(dl).getByText('Entidades fusionadas con las que ya había').nextSibling).toHaveTextContent('1')
    expect(within(dl).getByText('Elementos saltados').nextSibling).toHaveTextContent('2')
    expect(within(dl).getByText('Evidencias descartadas').nextSibling).toHaveTextContent('4')
    expect(within(dl).queryByText('Evidencias guardadas')).not.toBeInTheDocument()
    expect(screen.getByText('Fila 4: valor no válido')).toBeInTheDocument()
    expect(screen.getByText('Columna sin nombre')).toBeInTheDocument()
    expect(await screen.findByText(/Un solo «Deshacer» la quita entera/)).toBeInTheDocument()
    // dejó de sondear
    const n = calls.filter((c) => c.url.endsWith('/imports/i1')).length
    await act(() => new Promise((r) => setTimeout(r, 1200)))
    expect(calls.filter((c) => c.url.endsWith('/imports/i1')).length).toBe(n)
  }, 15000)

  it('una importación que falla enseña el motivo y no llama a onFinished', async () => {
    server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'queued' }), preview: null } },
      'GET /api/imports/i1': { body: job({ status: 'error', error: 'El mapeo no es válido: falta type_id' }) },
    })
    const { onFinished } = open({ initialFile: file() })
    expect(await screen.findByText('La importación ha fallado', undefined, { timeout: 3000 })).toBeInTheDocument()
    expect(screen.getByText('El mapeo no es válido: falta type_id')).toBeInTheDocument()
    expect(onFinished).not.toHaveBeenCalled()
  })

  it('cancelar en marcha llama a /cancel y muestra que el grafo no cambió', async () => {
    const calls = server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'running', progress: 10 }), preview: null } },
      'POST /api/imports/i1/cancel': { status: 202, body: {} },
      'GET /api/imports/i1': { body: job({ status: 'cancelled' }) },
    })
    const u = userEvent.setup()
    open({ initialFile: file() })
    await u.click(await screen.findByRole('button', { name: 'Cancelar importación' }))
    expect(calls.some((c) => c.url.endsWith('/cancel') && c.method === 'POST')).toBe(true)
    expect(await screen.findByText('Importación cancelada. El grafo no ha cambiado.', undefined, { timeout: 3000 })).toBeInTheDocument()
  })

  it('en el mapeo, Escape cancela la importación pendiente y cierra', async () => {
    const calls = server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'awaiting_mapping' }), preview: table } },
      'POST /api/imports/i1/cancel': { status: 202, body: {} },
    })
    const u = userEvent.setup()
    const { onClose } = open({ initialFile: file() })
    await screen.findByText('Cómo leer «datos.csv»')
    await u.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalled()
    expect(calls.some((c) => c.url.endsWith('/cancel'))).toBe(true)
  })

  it('en marcha, Escape no cierra (se perdería el progreso)', async () => {
    server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ status: 'running' }), preview: null } },
      'GET /api/imports/i1': { body: job({ status: 'running' }) },
    })
    const u = userEvent.setup()
    const { onClose } = open({ initialFile: file() })
    await screen.findByRole('progressbar')
    await u.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()
  })
})

describe('.mtgx', () => {
  it('muestra la equivalencia propuesta, editable, y envía {types}', async () => {
    const preview: ImportPreview = {
      ...table,
      columns: [],
      rows: [],
      types_found: { 'x.Dominio': 3, 'x.Raro': 1 },
      suggested: { types: { 'x.Dominio': 'rastro.Domain', 'x.Raro': 'rastro.Unknown' } },
    }
    const calls = server({
      'POST /api/graphs/g1/imports': { status: 201, body: { import: job({ format: 'core.mtgx', filename: 'a.mtgx', status: 'awaiting_mapping' }), preview } },
      'POST /api/imports/i1/start': { status: 202, body: {} },
      'GET /api/imports/i1': { body: job({ status: 'running' }) },
    })
    const u = userEvent.setup()
    open({ initialFile: file('a.mtgx') })
    const sel = await screen.findByRole('combobox', { name: 'Tipo de Rastro para x.Dominio' })
    expect(sel).toHaveValue('rastro.Domain')
    expect(screen.getByText('x.Dominio (3 entidades)')).toBeInTheDocument()
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de Rastro para x.Raro' }), 'rastro.Person')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/start'))).toBe(true))
    expect(JSON.parse(String(calls.find((c) => c.url.endsWith('/start'))!.body))).toEqual({
      mapping: { types: { 'x.Dominio': 'rastro.Domain', 'x.Raro': 'rastro.Person' } },
    })
  })
})

beforeEach(() => vi.unstubAllGlobals())
