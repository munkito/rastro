import { caseName, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'

/**
 * F3a-07 en el navegador real: con ≤ 50 entidades, tras distribuir y encuadrar se leen todas las etiquetas, también
 * si luego se abre la leyenda de «Ver por» y se vuelve a encuadrar (la leyenda quita alto al lienzo). Un «Ver por»
 * que agranda iconos (PageRank) cambia el dibujo: con él activo, distribuir de nuevo deja todas a la vista. La
 * prueba de `labelFit.test.ts` solo mira la cuenta del layout; esta mira lo que sigma dibuja.
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
type Probe = { __rastro: { labels(): string[]; allScreen(): Record<string, unknown> } }

async function seed(api: Api, graphId: string): Promise<number> {
  const E: { tmp_id: string; type_id: string; value: string; x: number; y: number }[] = []
  const L: [string, string][] = []
  // posiciones fijas (no aleatorias): la prueba tiene que fallar o pasar siempre igual
  const add = (type: string, value: string) => (
    E.push({ tmp_id: `t${E.length}`, type_id: `rastro.${type}`, value, x: (E.length * 97) % 900, y: (E.length * 61) % 600 }),
    value
  )
  const root = add('Domain', 'example.com')
  L.push([add('Organization', 'Example Org'), root])
  ;['www', 'mail', 'api', 'vpn', 'cdn', 'dev'].forEach((s, i) => {
    const d = add('Domain', `${s}.example.com`)
    L.push([root, d])
    for (let k = 0; k < (i % 3) + 1; k++) L.push([d, add('IPv4Address', `192.0.2.${i * 10 + k + 1}`)])
  })
  for (const u of ['admin', 'soporte', 'facturas']) L.push([root, add('EmailAddress', `${u}@example.com`)])
  const other = add('Domain', 'example.org')
  L.push([other, add('IPv4Address', '198.51.100.7')], [other, add('EmailAddress', 'info@example.org')], ['192.0.2.11', '198.51.100.7'])
  let r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities: E } }] },
  })
  expect(r.ok(), 'entidades').toBeTruthy()
  const st = await api.state(graphId)
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const links = L.map(([a, b], i) => ({ tmp_id: `l${i}`, source_id: id[a]!, target_id: id[b]! }))
  r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: st.version, ops: [{ op_id: crypto.randomUUID(), type: 'add_links', payload: { links } }] },
  })
  expect(r.ok(), 'enlaces').toBeTruthy()
  return E.length
}

test.describe('todas las etiquetas a la vista (≤ 50 entidades)', () => {
  let caseId = ''
  let graphId = ''
  let name = ''
  let n = 0
  test.beforeEach(async ({ api, page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    name = caseName('labels')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Etiquetas e2e')
    n = await seed(api, graphId)
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  for (const kind of ['Jerárquico', 'Ortogonal', 'Circular', 'Orgánico', 'En bloques por tipo']) {
    test(`${kind}: tras distribuir y con la leyenda de «Ver por» abierta`, async ({ page }) => {
      await openGraph(page, caseId, graphId)
      const missing = () =>
        page.evaluate(() => {
          const p = (window as unknown as Probe).__rastro
          const shown = new Set(p.labels())
          return Object.keys(p.allScreen()).filter((k) => !shown.has(k))
        })
      const fit = async () => {
        await page.locator('[data-graph-canvas]').focus()
        await page.keyboard.press('Shift+F')
        await page.waitForTimeout(700)
      }
      const distribute = async () => {
        // el aviso de la vez anterior fuera: el que se espera abajo es el de esta distribución
        const old = page.getByRole('button', { name: 'Cerrar el aviso' })
        if (await old.count()) await old.first().click()
        await page.getByRole('button', { name: 'Distribuir' }).click()
        await page.getByRole('menuitem', { name: kind }).click()
        const status = page.getByRole('group', { name: 'Estado del análisis' })
        await expect(status.getByText(/colocadas?\./)).toBeVisible({ timeout: 20_000 })
        await expect(status).not.toContainText('Distribuyendo', { timeout: 20_000 })
        await fit()
      }
      const viewBy = async (metric: string) => {
        await page.getByRole('button', { name: 'Ver por', exact: true }).click()
        await page.getByRole('menuitemradio', { name: metric }).click()
        await page.keyboard.press('Escape')
        const legend = page.getByRole('region', { name: `Leyenda: ${metric}` })
        // calculado de verdad (va en un worker): la leyenda ya trae su contenido, no «Calculando…»
        await expect(legend).toContainText(metric === 'Comunidades' ? 'Comunidad 1' : /más valor/i, { timeout: 15_000 })
      }
      expect(n).toBeLessThanOrEqual(50)
      await distribute()
      await expect.poll(missing, { message: 'tras distribuir', timeout: 4000 }).toEqual([])
      // un «Ver por» que solo colorea, abierto después: la leyenda quita alto y «Ver todo» aleja más
      await viewBy('Comunidades')
      await fit()
      await expect.poll(missing, { message: 'con la leyenda de Comunidades', timeout: 4000 }).toEqual([])
      // uno que agranda iconos: distribuir con él activo cuenta los tamaños
      await viewBy('Importancia (PageRank)')
      await distribute()
      await expect.poll(missing, { message: 'distribuido con PageRank activo', timeout: 4000 }).toEqual([])
    })
  }
})
