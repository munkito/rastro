import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { EditorView } from '@codemirror/view'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/test/utils'
import { editorLoader } from './editorLoader'
import { axeViolations, fakeServer, me } from './fakeServer'
import { MachineEditor, TEMPLATE } from './MachineEditor'
import { MachinesPage } from './MachinesPage'
import { detail, summary } from './testkit'

const problem = { path: 'steps/1/filter/where', line: 6, col: 14, code: 'expr_unknown_path', message: 'Ruta desconocida: entity.foo' }
const valid = (problems: unknown[] = []) => ({ valid: problems.length === 0, available: true, problems, confirm_steps: [], disclaimers: [] })

const view = () => EditorView.findFromDOM(document.querySelector('.cm-editor') as HTMLElement)!
const editorPage = (route: string) =>
  renderApp(
    <Routes>
      <Route path="/machines/:ref" element={<MachineEditor />} />
      <Route path="/machines" element={<p>lista</p>} />
    </Routes>,
    route,
  )

afterEach(() => vi.restoreAllMocks())

describe('editor de machines: validación en vivo', () => {
  it('valida al abrir y al escribir, y pone cada error en su línea y en la lista', async () => {
    const srv = fakeServer({ 'POST /api/machines/validate': (c) => ({ body: valid(String((c.body as { yaml: string }).yaml).includes('foo') ? [problem] : []) }) })
    editorPage('/machines/new')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    expect(srv.sent('POST /api/machines/validate')[0]!.body).toEqual({ yaml: TEMPLATE })
    // se escribe un error en la línea 6
    const v = view()
    const line = v.state.doc.line(6)
    v.dispatch({ changes: { from: line.from, to: line.to, insert: "      where: entity.foo == 'x'" } })
    expect(await screen.findByText('1 problema', {}, { timeout: 2000 })).toBeInTheDocument()
    const lines = document.querySelectorAll('.cm-line')
    expect(lines[5]).toHaveClass('cm-problem-line')
    expect(lines[4]).not.toHaveClass('cm-problem-line')
    expect(document.querySelector('.cm-problem-marker')).toHaveAttribute('aria-label', 'Error en la línea 6: Ruta desconocida: entity.foo')
    const list = screen.getByRole('list')
    const item = within(list).getByRole('button', { name: 'Línea 6, columna 14: Ruta desconocida: entity.foo' })
    // con problemas no se guarda
    expect(screen.getByRole('button', { name: 'Guardar' })).toBeDisabled()
    await userEvent.setup().click(item)
    expect(v.state.doc.lineAt(v.state.selection.main.head).number).toBe(6)
    expect(v.hasFocus || document.activeElement?.classList.contains('cm-content')).toBe(true)
  })

  it('Tab sale del editor y Ctrl+] sangra (sin indentWithTab)', async () => {
    fakeServer({ 'POST /api/machines/validate': { body: valid() } })
    editorPage('/machines/new')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    const u = userEvent.setup()
    const content = document.querySelector<HTMLElement>('.cm-content')!
    expect(content).toHaveAttribute('aria-label', 'Definición YAML de la machine')
    expect(content).toHaveAccessibleDescription(/Ctrl\+\] sangra/)
    const v = view()
    v.focus()
    v.dispatch({ selection: { anchor: 0 } })
    const before = v.state.doc.line(1).text
    await u.keyboard('{Control>}]{/Control}')
    expect(v.state.doc.line(1).text).toBe(`  ${before}`)
    await u.keyboard('{Control>}[[{/Control}')
    expect(v.state.doc.line(1).text).toBe(before)
    await u.tab()
    expect(content.contains(document.activeElement)).toBe(false)
    expect(v.state.doc.line(1).text).toBe(before)
  })

  it('guarda una nueva y lleva a su página', async () => {
    const created = detail({ ref: 'custom.1', source: 'custom', package: null, editable: true, version: 1, yaml: TEMPLATE })
    const srv = fakeServer({
      'POST /api/machines/validate': { body: valid() },
      'POST /api/machines': { status: 201, body: created },
      'GET /api/machines/custom.1': { body: created },
    })
    editorPage('/machines/new')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(srv.sent('POST /api/machines')).toHaveLength(2))
    expect(srv.sent('POST /api/machines')[1]!.body).toEqual({ yaml: TEMPLATE })
    expect(await screen.findByRole('heading', { name: 'Huella de dominio', level: 1 })).toBeInTheDocument()
  })

  it('un 409 de versión explica que otra persona la cambió', async () => {
    const mine = detail({ ref: 'custom.1', source: 'custom', package: null, editable: true, version: 3 })
    const srv = fakeServer({
      'GET /api/machines/custom.1': { body: mine },
      'POST /api/machines/validate': { body: valid() },
      'PUT /api/machines/custom.1': { status: 409, body: { detail: 'version_conflict', version: 4 } },
    })
    editorPage('/machines/custom.1')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText(/Otra persona la ha cambiado/)).toBeInTheDocument()
    expect(srv.sent('PUT')[0]!.body).toMatchObject({ version: 3 })
  })

  it('una de paquete se abre de solo lectura, con «Duplicar para editar» y sin validar', async () => {
    const srv = fakeServer({ 'GET /api/machines/core.domain_footprint': { body: detail() } })
    editorPage('/machines/core.domain_footprint')
    expect(await screen.findByText(/es de solo lectura/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Duplicar para editar/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Guardar' })).toBeNull()
    await waitFor(() => expect(document.querySelector('.cm-content')).toHaveAttribute('aria-readonly', 'true'))
    expect(srv.sent('POST /api/machines/validate')).toHaveLength(0)
  })

  it('salir con cambios pide confirmación en línea', async () => {
    fakeServer({ 'POST /api/machines/validate': { body: valid() } })
    editorPage('/machines/new')
    await screen.findByText('Sin problemas', {}, { timeout: 2000 })
    view().dispatch({ changes: { from: 0, insert: '# nota\n' } })
    const u = userEvent.setup()
    await u.click(screen.getByRole('button', { name: /Volver a machines/ }))
    expect(screen.getByRole('alert')).toHaveTextContent('Tienes cambios sin guardar.')
    await u.click(screen.getByRole('button', { name: 'Descartar cambios' }))
    expect(await screen.findByText('lista')).toBeInTheDocument()
  })

  it('axe no encuentra fallos en el editor', async () => {
    fakeServer({ 'POST /api/machines/validate': { body: valid([problem]) } })
    editorPage('/machines/new')
    await screen.findByText('1 problema', {}, { timeout: 2000 })
    expect(await axeViolations()).toEqual([])
  })
})

describe('el trozo del editor', () => {
  it('no se carga hasta abrir el editor', async () => {
    const load = vi.spyOn(editorLoader, 'load')
    fakeServer({ 'GET /api/machines': { body: [summary()] }, 'POST /api/machines/validate': { body: valid() } })
    renderApp(<MachinesPage />, '/machines')
    await screen.findByText('Huella de dominio')
    expect(load).not.toHaveBeenCalled()
    editorPage('/machines/new')
    await waitFor(() => expect(load).toHaveBeenCalledTimes(1))
  })

  it('solo editorLoader.ts importa yamlEditor (con import()), y nadie más importa CodeMirror', () => {
    const src = join(__dirname, '..', '..')
    const files = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((d) => (d.isDirectory() ? files(join(dir, d.name)) : /\.tsx?$/.test(d.name) ? [join(dir, d.name)] : []))
    const offenders = files(src)
      .filter((f) => !/\.test\.tsx?$/.test(f) && !f.endsWith('yamlEditor.ts') && !f.endsWith('editorLoader.ts'))
      .filter((f) => {
        const code = readFileSync(f, 'utf8')
        return /from '@codemirror\//.test(code) || /from '@lezer\//.test(code) || /^import (?!type)[^\n]*from '\.\/yamlEditor'/m.test(code)
      })
    expect(offenders).toEqual([])
    expect(readFileSync(join(__dirname, 'editorLoader.ts'), 'utf8')).toMatch(/import\('\.\/yamlEditor'\)/)
  })
})

void me
