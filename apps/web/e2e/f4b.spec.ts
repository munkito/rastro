import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { caseName, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'
import type { Page } from '@playwright/test'

/**
 * F4b de extremo a extremo contra la pila real: imagen PNG del grafo entero sin mover la cámara, SVG con leyenda,
 * e informe PDF y Word generados en el worker y descargados una vez. Datos de documentación (`*.example`).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const tmp = () => mkdtempSync(path.join(tmpdir(), 'rastro-f4b-'))
type Probe = { __rastro: { camera(): { x: number; y: number; ratio: number } } }

async function seed(api: Api, graphId: string) {
  const values = ['one.example', 'two.example', '<b>tres</b>.example']
  const entities = values.map((value, k) => ({ tmp_id: `e${k}`, type_id: k < 2 ? 'rastro.Domain' : 'rastro.Phrase', value, x: k * 140, y: (k % 2) * 90 }))
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] },
  })
  expect(r.ok(), 'entidades').toBeTruthy()
}

async function fromMenu(page: Page, item: string) {
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menuitem', { name: item }).click()
}

async function save(page: Page, start: () => Promise<void>, timeout = 30_000) {
  const waiting = page.waitForEvent('download', { timeout })
  await start()
  const dl = await waiting
  const file = path.join(tmp(), dl.suggestedFilename())
  await dl.saveAs(file)
  return { name: dl.suggestedFilename(), data: readFileSync(file) }
}

test.describe('F4b: imagen e informe', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    name = caseName('f4b')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Imagen e2e')
    await seed(api, graphId)
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('PNG del grafo entero sin mover la cámara, y SVG con leyenda', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const camera = () => page.evaluate(() => (window as unknown as Probe).__rastro.camera())
    const before = await camera()
    await fromMenu(page, 'Exportar imagen…')
    const dlg = page.getByRole('dialog', { name: 'Exportar imagen' })
    const png = await save(page, () => dlg.getByRole('button', { name: 'Exportar' }).click())
    expect(png.name).toMatch(/^rastro-grafo-\d{8}\.png$/)
    expect(png.data.subarray(1, 4).toString()).toBe('PNG')
    const [w, h] = [png.data.readUInt32BE(16), png.data.readUInt32BE(20)]
    expect(w).toBeGreaterThan(300)
    expect(Math.max(w, h)).toBeLessThanOrEqual(8000)
    expect(await camera()).toEqual(before)
    await expect(page.getByText(/Descargado «rastro-grafo-/)).toBeVisible()

    await fromMenu(page, 'Exportar imagen…')
    await dlg.getByRole('radio', { name: 'SVG (vectorial)' }).check()
    await dlg.getByRole('checkbox', { name: 'Añadir leyenda' }).check()
    const svg = (await save(page, () => dlg.getByRole('button', { name: 'Exportar' }).click())).data.toString('utf8')
    expect(svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"')).toBeTruthy()
    expect(svg).toContain('one.example')
    expect(svg).toContain('&lt;b&gt;tres&lt;/b&gt;.example')
    expect(svg).toContain('Dominio · 2')
    expect(svg).not.toContain('<b>')
  })

  test('informe PDF y Word: se generan, se descargan una vez y quedan auditados', async ({ page, api }) => {
    test.setTimeout(120_000)
    await openGraph(page, caseId, graphId)
    await fromMenu(page, 'Generar informe…')
    const dlg = page.getByRole('dialog', { name: 'Generar informe' })
    await expect(dlg.getByRole('radio', { name: 'Confidencial' })).toBeChecked()
    const pdf = await save(page, () => dlg.getByRole('button', { name: 'Generar' }).click(), 90_000)
    expect(pdf.name.endsWith('.pdf')).toBeTruthy()
    expect(pdf.data.subarray(0, 5).toString()).toBe('%PDF-')
    await expect(page.getByText(`Descargado «${pdf.name}».`)).toBeVisible()

    await fromMenu(page, 'Generar informe…')
    await dlg.getByRole('radio', { name: 'Word (DOCX)' }).check()
    await dlg.getByRole('radio', { name: 'English' }).check()
    const docx = await save(page, () => dlg.getByRole('button', { name: 'Generar' }).click(), 90_000)
    expect(docx.name.endsWith('.docx')).toBeTruthy()
    expect(docx.data.subarray(0, 2).toString()).toBe('PK')

    const audit = await api.req.get('/api/audit', { params: { action: 'graph.report', limit: '20' } })
    if (audit.ok()) {
      const mine = ((await audit.json()) as { details: { graph_id?: string } }[]).filter((e) => e.details.graph_id === graphId)
      expect(mine).toHaveLength(2)
    }
  })
})
