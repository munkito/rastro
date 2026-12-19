import { caseName, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'

/**
 * F3a de extremo a extremo: buscar, camino, ocultar/aislar, filtrar y un layout que se deshace de
 * una vez, contra la pila real. Los datos son de documentación (example.com, 192.0.2.0/24).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const status = (page: import('@playwright/test').Page) => page.getByRole('group', { name: 'Estado del análisis' })
type Probe = { __rastro: { state(): { selection: string[] } } }

async function seed(api: Api, graphId: string): Promise<Record<string, string>> {
  const values = ['example.com', 'www.example.com', 'mail.example.com', '192.0.2.1', '192.0.2.2', 'Café.example.com']
  const types = ['Domain', 'Domain', 'Domain', 'IPv4Address', 'IPv4Address', 'Domain']
  const entities = values.map((value, i) => ({ tmp_id: `t${i}`, type_id: `rastro.${types[i]}`, value, x: i * 90, y: (i % 2) * 60 }))
  let r = await api.req.post(`/api/graphs/${graphId}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } })
  expect(r.ok(), 'entidades').toBeTruthy()
  const st = await api.state(graphId)
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const pairs = [['example.com', 'www.example.com'], ['example.com', 'mail.example.com'], ['www.example.com', '192.0.2.1'], ['mail.example.com', '192.0.2.2']]
  const links = pairs.map(([a, b], i) => ({ tmp_id: `l${i}`, source_id: id[a!], target_id: id[b!] }))
  r = await api.req.post(`/api/graphs/${graphId}/ops`, { headers: CSRF, data: { base_version: st.version, ops: [{ op_id: crypto.randomUUID(), type: 'add_links', payload: { links } }] } })
  expect(r.ok(), 'enlaces').toBeTruthy()
  return id
}

test.describe('análisis del grafo F3a', () => {
  let caseId = ''
  let graphId = ''
  let name = ''
  let id: Record<string, string> = {}

  test.beforeEach(async ({ api }) => {
    name = caseName('f3a')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Análisis e2e')
    id = await seed(api, graphId)
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  const selection = (page: import('@playwright/test').Page) => page.evaluate(() => (window as unknown as Probe).__rastro.state().selection)

  test('buscar sin acentos, camino entre dos y ocultar/aislar', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const canvas = page.locator('[data-graph-canvas]')
    await canvas.focus()
    await page.keyboard.press('Control+f')
    const box = page.getByRole('searchbox', { name: 'Buscar en el grafo' })
    await box.fill('CAFE')
    await expect(page.getByRole('search').getByRole('status')).toHaveText('1 coincidencia')
    await box.press('Enter')
    await expect.poll(() => selection(page)).toEqual([id['Café.example.com']])
    await box.press('Escape')
    await expect(box).toBeHidden()

    // camino 192.0.2.1 → 192.0.2.2: búsqueda para seleccionar cada extremo
    await canvas.focus()
    await page.keyboard.press('Control+f')
    await box.fill('192.0.2')
    await box.press('Enter')
    await box.press('Escape')
    await page.getByRole('button', { name: 'Analizar' }).click()
    await page.getByRole('menuitem', { name: 'Todas las entidades del mismo tipo' }).click()
    await expect.poll(async () => (await selection(page)).length).toBe(2)
    await page.getByRole('button', { name: 'Analizar' }).click()
    await page.getByRole('menuitem', { name: 'Camino más corto entre las 2 seleccionadas' }).click()
    await expect(status(page).getByText('Camino de 4 saltos resaltado.')).toBeVisible()
    await page.getByRole('button', { name: 'Analizar' }).click()
    await page.getByRole('menuitem', { name: 'Camino más corto siguiendo la dirección' }).click()
    await expect(status(page).getByText('No hay camino entre esas dos entidades.')).toBeVisible()

    // aislar las dos IP: el resto (4) queda oculto; mostrar todo lo devuelve
    await page.getByRole('button', { name: 'Analizar' }).click()
    await page.getByRole('menuitem', { name: 'Aislar la selección' }).click()
    await expect(status(page).getByText('4 entidades ocultas')).toBeVisible()
    await page.getByRole('button', { name: 'Mostrar todo' }).click()
    await expect(status(page).getByText(/entidades ocultas/)).toBeHidden()
  })

  test('filtro con regex inválida se explica; un layout se deshace de una vez', async ({ page, api }) => {
    test.setTimeout(90_000)
    await openGraph(page, caseId, graphId)
    await page.locator('[data-graph-canvas]').focus()
    await page.keyboard.press('Control+Shift+F')
    await page.getByLabel('Condición 1', { exact: true }).selectOption('prop')
    await page.getByLabel('Comparación (condición 1)').selectOption('regex')
    await page.getByLabel('Valor (condición 1)').fill('(')
    await page.getByRole('button', { name: 'Resaltar' }).click()
    await expect(page.getByText('La expresión regular no es válida.')).toBeVisible()
    await page.getByLabel('Valor (condición 1)').fill('^mail')
    await page.getByRole('button', { name: 'Seleccionar' }).click()
    await expect.poll(() => selection(page)).toEqual([id['mail.example.com']])

    const before = Object.fromEntries((await api.state(graphId)).entities.map((e) => [e.id, [e.x, e.y]]))
    await page.getByRole('button', { name: 'Distribuir' }).click()
    await page.getByRole('menuitem', { name: 'Circular' }).click()
    await expect(status(page).getByText(/entidades colocadas/)).toBeVisible()
    await expect(page.getByText('Guardado')).toBeVisible()
    await expect.poll(async () => (await api.state(graphId)).entities.some((e) => before[e.id]![0] !== e.x || before[e.id]![1] !== e.y)).toBe(true)
    await page.locator('[data-graph-canvas]').focus()
    await page.keyboard.press('Control+z')
    await expect.poll(async () => Object.fromEntries((await api.state(graphId)).entities.map((e) => [e.id, [e.x, e.y]]))).toEqual(before)
  })
})
