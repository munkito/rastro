import type { Page } from '@playwright/test'
import { caseName, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'

/**
 * Criterio de cierre del MVP (F2-13): desde el menú contextual, la cadena Domain → IPv4 → AS con
 * resultados en directo y la procedencia de cada nodo en el detalle.
 *
 * Usa las fuentes reales (DNS de Cloudflare y RIPEstat) contra `example.com`, un dominio reservado
 * para documentación: necesita salida a Internet desde el worker. La lógica de cada fuente se
 * prueba sin red con respuestas grabadas (plugins/core/tests).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const DOMAIN = 'example.com'

async function addDomain(api: Api, graphId: string): Promise<void> {
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: {
      base_version: 0,
      ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities: [{ tmp_id: 't1', type_id: 'rastro.Domain', value: DOMAIN, x: 0, y: 0 }] } }],
    },
  })
  expect(r.ok(), 'añadir el dominio').toBeTruthy()
}

async function rightClick(page: Page, label: string): Promise<void> {
  const canvas = page.locator('[data-graph-canvas]')
  // los resultados se colocan alrededor de la entrada: se encuadra todo para que la entidad esté a la vista
  await canvas.focus()
  await page.keyboard.press('Shift+F')
  const box = (await canvas.boundingBox())!
  let p: { x: number; y: number } | null = null
  const inside = (q: { x: number; y: number } | null) => Boolean(q && q.x > 8 && q.y > 8 && q.x < box.width - 8 && q.y < box.height - 8)
  await expect
    .poll(async () => inside((p = await page.evaluate((v) => (window as unknown as { __rastro: { screenOf(v: string): { x: number; y: number } | null } }).__rastro.screenOf(v), label))), { timeout: 15_000 })
    .toBe(true)
  await page.mouse.click(box.x + p!.x, box.y + p!.y, { button: 'right' })
}

async function runFromMenu(page: Page, name: RegExp): Promise<void> {
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  await menu.getByRole('menuitem', { name }).click()
  await expect(menu).toBeHidden()
}

test.describe('transforms F2', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    name = caseName('f2')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Cadena e2e')
    await addDomain(api, graphId)
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('Domain → IPv4 → AS desde el menú, en directo y con procedencia', async ({ page, api }) => {
    test.setTimeout(120_000)
    await openGraph(page, caseId, graphId)
    await page.locator('[data-graph-canvas]').focus()

    await rightClick(page, DOMAIN)
    await runFromMenu(page, /A Direcciones IPv4/)
    const output = page.getByRole('region', { name: 'Salida de transforms' })
    await expect(output.getByText('Terminada').first()).toBeVisible({ timeout: 45_000 })

    let ip = ''
    await expect
      .poll(async () => (ip = (await api.state(graphId)).entities.find((e) => e.type_id === 'rastro.IPv4Address')?.value ?? ''), { timeout: 15_000 })
      .not.toBe('')
    // llega al lienzo sin recargar (WebSocket + ops del servidor)
    await rightClick(page, ip)
    await runFromMenu(page, /Sistema autónomo de la IP/)
    await expect(output.getByText('Terminada').nth(1)).toBeVisible({ timeout: 45_000 })
    await expect
      .poll(async () => (await api.state(graphId)).entities.some((e) => e.type_id === 'rastro.AS'), { timeout: 15_000 })
      .toBe(true)
    const as = (await api.state(graphId)).entities.find((e) => e.type_id === 'rastro.AS')!.value

    // procedencia en el detalle del AS
    await rightClick(page, as)
    await page.keyboard.press('Escape') // cierra el menú; la entidad queda seleccionada
    const detail = page.getByRole('complementary', { name: 'Detalle' })
    await expect(detail.getByText('core.ripestat.ip_to_as', { exact: true })).toBeVisible()
    await expect(detail.getByText('RIPEstat Data API')).toBeVisible()
    await expect(detail.getByText(/SHA-256/)).toBeVisible()
  })

  test('el menú se abre con el teclado y Escape lo cierra', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const canvas = page.locator('[data-graph-canvas]')
    await canvas.focus()
    await page.keyboard.press('ArrowRight') // activa la entidad más cercana
    await page.keyboard.press('Shift+F10')
    const menu = page.getByRole('menu')
    await expect(menu).toBeVisible()
    await expect(page.getByRole('searchbox', { name: 'Buscar transform' })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(menu).toBeHidden()
  })
})
