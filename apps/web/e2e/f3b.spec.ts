import { caseName, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'

/**
 * F3b de extremo a extremo contra la pila real: «Ver por» recordado al recargar, colecciones (abrir por teclado, sacar
 * una, desagrupar y recordarlo) y «Buscar» en todos los casos abriendo la entidad. Datos de documentación.
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
type Probe = { __rastro: { state(): { selection: string[] }; screenOf(v: string): { x: number; y: number } | null } }
const N = 30

async function seed(api: Api, graphId: string, hub: string): Promise<Record<string, string>> {
  const entities = [{ tmp_id: 'h', type_id: 'rastro.Domain', value: hub, x: 0, y: 0 }]
  for (let i = 0; i < N; i++) entities.push({ tmp_id: `i${i}`, type_id: 'rastro.IPv4Address', value: `198.51.100.${i + 1}`, x: Math.cos(i) * 300, y: Math.sin(i) * 300 })
  entities.push({ tmp_id: 'o', type_id: 'rastro.Organization', value: 'Example Org', x: -400, y: 0 })
  let r = await api.req.post(`/api/graphs/${graphId}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } })
  expect(r.ok(), 'entidades').toBeTruthy()
  const st = await api.state(graphId)
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const links = [{ tmp_id: 'lo', source_id: id['Example Org']!, target_id: id[hub]! }]
  for (let i = 0; i < N; i++) links.push({ tmp_id: `l${i}`, source_id: id[hub]!, target_id: id[`198.51.100.${i + 1}`]! })
  r = await api.req.post(`/api/graphs/${graphId}/ops`, { headers: CSRF, data: { base_version: st.version, ops: [{ op_id: crypto.randomUUID(), type: 'add_links', payload: { links } }] } })
  expect(r.ok(), 'enlaces').toBeTruthy()
  return id
}

test.describe('F3b: escalar el grafo', () => {
  let caseId = ''
  let graphId = ''
  let name = ''
  let hub = ''
  let id: Record<string, string> = {}

  test.beforeEach(async ({ api }) => {
    name = caseName('f3b')
    hub = `hub-${Date.now().toString(36)}.example.net`
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Escala e2e')
    id = await seed(api, graphId, hub)
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('«Ver por» muestra su leyenda y se recuerda al recargar', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    await page.getByRole('button', { name: 'Ver por', exact: true }).click()
    await page.getByRole('menuitemradio', { name: 'Importancia (PageRank)' }).click()
    await page.keyboard.press('Escape')
    const legend = page.getByRole('region', { name: 'Leyenda: Importancia (PageRank)' })
    await expect(legend).toBeVisible()
    // se guarda a los 600 ms: se espera a que salga el PUT antes de recargar
    await page.waitForResponse((r) => r.url().includes('/prefs') && r.request().method() === 'PUT')
    await page.reload()
    await expect(page.getByRole('region', { name: 'Leyenda: Importancia (PageRank)' })).toBeVisible()
    await page.getByRole('button', { name: 'Quitar «Ver por»' }).click()
    await expect(page.getByRole('region', { name: /^Leyenda/ })).toBeHidden()
  })

  test('colección: se abre por teclado, se saca una, se desagrupa y se recuerda al recargar', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const label = `${N} × Dirección IPv4`
    // el nodo de colección está en el lienzo y la lista del detalle lo ofrece como botón
    await expect.poll(() => page.evaluate((l) => (window as unknown as Probe).__rastro.screenOf(l), label)).not.toBeNull()
    const open = page.getByRole('button', { name: label })
    await open.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: new RegExp(`^${label}`) })).toBeFocused()
    await page.getByLabel('Filtrar miembros').fill('198.51.100.7')
    await page.getByRole('checkbox', { name: '198.51.100.7' }).check()
    await page.getByRole('button', { name: 'Sacar del grupo (1)' }).click()
    await expect(page.getByRole('heading', { name: new RegExp(`^${N - 1} × Dirección IPv4`) })).toBeVisible()
    await page.getByRole('button', { name: 'Desagrupar todo' }).click()
    await expect.poll(() => page.evaluate((l) => (window as unknown as Probe).__rastro.screenOf(l), `${N - 1} × Dirección IPv4`)).toBeNull()
    await page.waitForResponse((r) => r.url().includes('/prefs') && r.request().method() === 'PUT')
    await page.reload()
    await expect(page.getByRole('toolbar')).toBeVisible()
    // tras recargar sigue desagrupada: las IP se ven sueltas y no hay colecciones que abrir
    await expect.poll(() => page.evaluate(() => (window as unknown as Probe).__rastro.screenOf('198.51.100.3'))).not.toBeNull()
    await page.waitForTimeout(800)
    await expect(page.getByRole('button', { name: /× Dirección IPv4/ })).toHaveCount(0)
  })

  test('seleccionar un miembro desde la búsqueda del grafo lo saca de su colección y lo avisa', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    await expect(page.getByRole('button', { name: `${N} × Dirección IPv4` })).toBeVisible()
    await page.locator('[data-graph-canvas]').focus()
    await page.keyboard.press('Control+f')
    const box = page.getByRole('searchbox', { name: 'Buscar en el grafo' })
    await box.fill('198.51.100.12')
    await box.press('Enter')
    await expect.poll(() => page.evaluate(() => (window as unknown as Probe).__rastro.state().selection)).toEqual([id['198.51.100.12']])
    await expect(page.getByText('Lo seleccionado estaba en una colección: se ha sacado para mostrarlo.')).toBeVisible()
  })

  test('«Buscar» en todos los casos abre la entidad seleccionada en su grafo', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('link', { name: 'Buscar' }).click()
    await page.getByLabel('Valor que buscas').fill(hub)
    await page.getByRole('button', { name: 'Buscar' }).click()
    const hit = page.getByRole('link', { name: new RegExp(hub.replace(/\./g, '\\.')) }).first()
    await expect(hit).toBeVisible()
    await hit.click()
    await expect(page.getByRole('toolbar')).toBeVisible()
    await expect.poll(() => page.evaluate(() => (window as unknown as Probe).__rastro?.state().selection ?? [])).toEqual([id[hub]])
    await expect(page).not.toHaveURL(/entity=/)
  })
})
