import type { Page } from '@playwright/test'
import { caseName, expect, openGraph, test } from './fixtures'
import type { Api, ApiEntity, ApiState } from './fixtures'

/**
 * Cierre de F6b-1 (docs/F6b-1-PLAN.md, E8): un transform de cada paquete nuevo desde el menú contextual,
 * «Actualizar ahora» de `infra.tor_exits` y `infra.tor.ip_exit` marcando una IP, y la atribución del BOE en la
 * procedencia. Todas las fuentes son las simuladas de `scripts/e2e/sources_stub.py` (docker-compose.e2e.yml, que
 * `check_full.sh` levanta, con `RASTRO_CONTACT_EMAIL` puesto): IP y dominios de documentación y nombres inventados.
 * Hace falta una cuenta de administración (los conjuntos de datos solo los gestiona `admin`).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const BOE = /Agencia Estatal Boletín Oficial del Estado/

type Raw = ApiEntity & { properties?: Record<string, unknown>; provenance?: { attribution?: string | null }[] }
type RawState = Omit<ApiState, 'entities' | 'links'> & { entities: Raw[]; links: { label?: string | null; source_id: string; target_id: string }[] }

interface Dataset {
  id: string
  state: string
  records: number
  enabled: boolean
  last_success_at: string | null
  last_error: string | null
}

const rawState = async (api: Api, graphId: string) => (await api.state(graphId)) as unknown as RawState
const find = (s: RawState, type: string, value?: string) => s.entities.find((e) => e.type_id === type && (value === undefined || e.value === value))

async function seed(api: Api, graphId: string, items: { type: string; value: string }[]): Promise<void> {
  const entities = items.map((e, i) => ({ tmp_id: `t${i}`, type_id: e.type, value: e.value, x: i * 700, y: 0 }))
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] },
  })
  expect(r.ok(), 'añadir las entidades de partida').toBeTruthy()
}

async function rightClick(page: Page, label: string): Promise<void> {
  const canvas = page.locator('[data-graph-canvas]')
  await canvas.focus()
  await page.keyboard.press('Shift+F') // los resultados se colocan alrededor: se encuadra todo
  const box = (await canvas.boundingBox())!
  let p: { x: number; y: number } | null = null
  let prev: { x: number; y: number } | null = null
  const inside = (q: { x: number; y: number } | null) => Boolean(q && q.x > 8 && q.y > 8 && q.x < box.width - 8 && q.y < box.height - 8)
  // Shift+F anima la cámara: se espera a que el nodo esté dentro y quieto (dos lecturas iguales) antes de pulsar
  const settled = () => Boolean(p && prev && Math.abs(p.x - prev.x) < 1 && Math.abs(p.y - prev.y) < 1)
  await expect
    .poll(async () => {
      prev = p
      p = await page.evaluate((v) => (window as unknown as { __rastro: { screenOf(v: string): { x: number; y: number } | null } }).__rastro.screenOf(v), label)
      return inside(p) && settled()
    }, { timeout: 15_000, intervals: [250] })
    .toBe(true)
  await page.mouse.click(box.x + p!.x, box.y + p!.y, { button: 'right' })
}

/** Menú contextual de `label` → transform por su nombre → (si lleva aviso) «Aceptar y ejecutar» → «Terminada». */
async function runTransform(page: Page, label: string, name: string, opts: { disclaimer?: boolean; status?: 'Terminada' | 'Con error' } = {}): Promise<void> {
  await rightClick(page, label)
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  await page.getByRole('searchbox', { name: 'Buscar transform' }).fill(name)
  await menu.getByRole('menuitem', { name }).click()
  if (opts.disclaimer) {
    const accept = page.getByRole('button', { name: 'Aceptar y ejecutar' })
    // el aviso se acepta una vez por usuario: si ya se aceptó, el transform se lanza directamente
    if (await accept.waitFor({ state: 'visible', timeout: 4_000 }).then(() => true, () => false)) await accept.click()
  }
  if (await menu.isVisible()) await page.keyboard.press('Escape')
  const row = page.getByRole('region', { name: 'Salida de transforms' }).getByRole('listitem').filter({ hasText: name }).first()
  await expect(row.getByText(opts.status ?? 'Terminada', { exact: true })).toBeVisible({ timeout: 60_000 })
}

async function dataset(api: Api, id: string): Promise<Dataset> {
  const r = await api.req.get(`/api/admin/datasets/${id}`)
  expect(r.ok(), `leer el conjunto ${id}`).toBeTruthy()
  return (await r.json()) as Dataset
}

/** Espera a que `id` tenga una descarga correcta posterior a `before`, o falla con su último error. */
async function waitDownloaded(api: Api, id: string, before: string | null): Promise<Dataset> {
  const until = Date.now() + 120_000
  let d = await dataset(api, id)
  while (Date.now() < until) {
    d = await dataset(api, id)
    if (d.state === 'ok' && d.last_success_at !== before && d.records > 0) return d
    await new Promise((r) => setTimeout(r, 1_500))
  }
  throw new Error(`el conjunto ${id} no se descargó: estado ${d.state}, ${d.last_error ?? 'sin error'}`)
}

/** Conjuntos que esta prueba encendió: se vuelven a apagar al terminar (el BORME va apagado por defecto, Q1). */
const switchedOn = new Set<string>()

/** «Actualizar ahora» por la API (el de Tor se prueba por la interfaz). `enable` enciende los que vienen apagados. */
async function download(api: Api, id: string, enable = false): Promise<Dataset> {
  if (enable && !(await dataset(api, id)).enabled) {
    switchedOn.add(id)
    const r = await api.req.patch(`/api/admin/datasets/${id}`, { headers: CSRF, data: { enabled: true } })
    expect(r.ok(), `encender ${id}`).toBeTruthy()
  }
  const before = (await dataset(api, id)).last_success_at
  for (let i = 0; i < 12; i++) {
    const r = await api.req.post(`/api/admin/datasets/${id}/refresh`, { headers: CSRF })
    if (r.status() === 202) break
    expect([409, 429], `actualizar ${id}: ${r.status()} ${await r.text()}`).toContain(r.status())
    await new Promise((res) => setTimeout(res, 5_000)) // en curso o pedido hace poco
  }
  return waitDownloaded(api, id, before)
}

test.describe('F6b-1 · paquetes nuevos', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    const r = await api.req.get('/api/admin/datasets')
    test.skip(!r.ok(), 'la cuenta de pruebas no es de administración (los conjuntos de datos son solo de admin)')
    expect(((await r.json()) as { datasets_enabled: boolean }).datasets_enabled, 'RASTRO_DATASETS apagado en el servidor').toBeTruthy()
    name = caseName('f6b1')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'F6b-1')
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
    for (const id of switchedOn) {
      const r = await api.req.patch(`/api/admin/datasets/${id}`, { headers: CSRF, data: { enabled: false } })
      expect(r.ok(), `apagar ${id}`).toBeTruthy()
      switchedOn.delete(id)
    }
  })

  test('infra: «Actualizar ahora» de Nodos de salida de Tor y la IP marcada como nodo de salida', async ({ page, api }) => {
    test.setTimeout(180_000)
    const before = (await dataset(api, 'infra.tor_exits')).last_success_at
    await page.goto('/admin/datasets')
    await expect(page.getByRole('heading', { name: 'Conjuntos de datos' })).toBeVisible()
    const row = page.getByRole('row').filter({ hasText: 'infra.tor_exits' })
    const button = row.getByRole('button', { name: 'Actualizar ahora: Nodos de salida de Tor' })
    await expect(button).toBeEnabled()
    await button.click()
    // un 429 «pedido hace poco» (la actualización automática acaba de correr) se reintenta una vez
    if (await row.getByText(/Se pidió hace poco/).isVisible({ timeout: 2_000 }).catch(() => false)) {
      await page.waitForTimeout(61_000)
      await button.click()
    }
    const d = await waitDownloaded(api, 'infra.tor_exits', before)
    expect(d.records).toBe(2)
    await expect(row.getByText('Al día')).toBeVisible({ timeout: 20_000 })

    await seed(api, graphId, [{ type: 'rastro.IPv4Address', value: '198.51.100.7' }])
    await openGraph(page, caseId, graphId)
    await runTransform(page, '198.51.100.7', '¿Nodo de salida de Tor?')
    await expect
      .poll(async () => find(await rawState(api, graphId), 'rastro.IPv4Address', '198.51.100.7')?.properties?.tor_exit, { timeout: 15_000 })
      .toBe(true)
  })

  test('infra: Team Cymru (IP → AS) y mnemonic (historial DNS)', async ({ page, api }) => {
    test.setTimeout(180_000)
    await seed(api, graphId, [
      { type: 'rastro.IPv4Address', value: '203.0.113.10' },
      { type: 'rastro.DNSName', value: 'demo.example' },
    ])
    await openGraph(page, caseId, graphId)
    await runTransform(page, '203.0.113.10', 'Sistema autónomo de la IP (Team Cymru)')
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.AS', 'AS64496')), { timeout: 15_000 }).toBe(true)
    await runTransform(page, 'demo.example', 'Historial DNS (mnemonic)')
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.IPv4Address', '198.51.100.7')), { timeout: 15_000 }).toBe(true)
  })

  test('vulns: CISA KEV, EPSS y OSV de un CVE', async ({ page, api }) => {
    test.setTimeout(240_000)
    await download(api, 'vulns.kev')
    await seed(api, graphId, [{ type: 'rastro.CVE', value: 'CVE-2099-0001' }])
    await openGraph(page, caseId, graphId)
    await runTransform(page, 'CVE-2099-0001', '¿Explotada? (CISA KEV)')
    await expect.poll(async () => find(await rawState(api, graphId), 'rastro.CVE', 'CVE-2099-0001')?.properties?.kev, { timeout: 15_000 }).toBe(true)
    await runTransform(page, 'CVE-2099-0001', 'Probabilidad de explotación (EPSS)')
    await runTransform(page, 'CVE-2099-0001', 'Paquetes afectados (OSV)')
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.Package', 'PyPI:example-lib')), { timeout: 15_000 }).toBe(true)
  })

  test('registries: GLEIF, SEC y BORME, con la atribución del BOE en la procedencia', async ({ page, api }) => {
    test.setTimeout(300_000)
    await download(api, 'registries.sec_tickers')
    await download(api, 'registries.borme', true)
    await seed(api, graphId, [
      { type: 'rastro.Organization', value: 'Ejemplo E2E Holding SL' },
      { type: 'rastro.Organization', value: 'Ejemplo E2E Corp' },
    ])
    await openGraph(page, caseId, graphId)
    await runTransform(page, 'Ejemplo E2E Holding SL', 'Entidad en GLEIF (LEI y matrices)')
    await expect.poll(async () => Boolean((await rawState(api, graphId)).entities.some((e) => e.type_id === 'rastro.Address')), { timeout: 15_000 }).toBe(true)
    await runTransform(page, 'Ejemplo E2E Corp', 'Empresa en la SEC (EDGAR)')
    await expect.poll(async () => find(await rawState(api, graphId), 'rastro.Organization', 'Ejemplo E2E Corp')?.properties?.cik, { timeout: 15_000 }).toBe('0000999999')

    await runTransform(page, 'Ejemplo E2E Holding SL', 'Cargos y actos del BORME de la empresa', { disclaimer: true })
    // el BORME simulado trae un nombramiento (Martín Soler, Lucía) y un cese (Ortega Prieto, Marcos): llegan en cualquier orden
    const people = async () => (await rawState(api, graphId)).entities.filter((e) => e.type_id === 'rastro.Person')
    await expect.poll(async () => (await people()).map((e) => e.value.toLowerCase()).sort().join(' | '), { timeout: 15_000 }).toMatch(/mart[ií]n soler.*\| .*ortega prieto|ortega prieto.*\| .*mart[ií]n soler/)
    const person = (await people()).find((e) => /mart[ií]n soler/i.test(e.value)) as Raw | undefined
    expect(person!.provenance?.some((p) => BOE.test(p.attribution ?? ''))).toBe(true)

    // la atribución se ve en la procedencia del detalle
    await rightClick(page, person!.value)
    await page.keyboard.press('Escape') // cierra el menú; la entidad queda seleccionada
    const detail = page.getByRole('complementary', { name: 'Detalle' })
    // la persona puede salir en dos actos del BORME: la procedencia trae entonces dos registros del mismo transform,
    // el segundo plegado en «más» (revisión del 23/12/2026: la prueba pedía uno solo y fallaba con los dos)
    await expect(detail.getByText('registries.borme.company', { exact: true }).first()).toBeVisible()
    await expect(detail.getByText(BOE).first()).toBeVisible()
  })

  test('sanctions: posible coincidencia de una persona con las listas', async ({ page, api }) => {
    test.setTimeout(300_000)
    for (const id of ['sanctions.eu_fsf', 'sanctions.ofac_sdn', 'sanctions.ofac_cons', 'sanctions.un_sc']) await download(api, id)
    await seed(api, graphId, [{ type: 'rastro.Person', value: 'Pérez García, Ana' }])
    await openGraph(page, caseId, graphId)
    await runTransform(page, 'Pérez García, Ana', 'Persona en listas de sanciones', { disclaimer: true })
    let entry: Raw | undefined
    await expect.poll(async () => (entry = find(await rawState(api, graphId), 'rastro.SanctionsEntry')) !== undefined, { timeout: 15_000 }).toBe(true)
    const state = await rawState(api, graphId)
    expect(state.links.some((l) => /posible coincidencia/.test(l.label ?? ''))).toBe(true)
    // nunca se funde con la persona investigada
    expect(find(state, 'rastro.Person', 'Pérez García, Ana')).toBeDefined()
    expect(entry!.value).toMatch(/^(UE|OFAC|ONU)/)
  })

  test('crypto, geo y breaches: una dirección Bitcoin, una dirección postal y un correo', async ({ page, api }) => {
    test.setTimeout(240_000)
    await seed(api, graphId, [
      { type: 'rastro.CryptoWallet', value: '1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2' },
      { type: 'rastro.Address', value: 'Calle Ejemplo 1, Madrid' },
      { type: 'rastro.EmailAddress', value: 'ana@example.example' },
    ])
    await openGraph(page, caseId, graphId)
    await runTransform(page, '1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2', 'Saldo y transacciones de una dirección Bitcoin')
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.CryptoTransaction')), { timeout: 15_000 }).toBe(true)
    await runTransform(page, 'Calle Ejemplo 1, Madrid', 'Dirección → coordenadas (Nominatim)', { disclaimer: true })
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.Location')), { timeout: 15_000 }).toBe(true)
    await runTransform(page, 'ana@example.example', 'Filtraciones del correo (XposedOrNot)', { disclaimer: true })
    await expect.poll(async () => Boolean(find(await rawState(api, graphId), 'rastro.Breach', 'Ejemplo Foro')), { timeout: 15_000 }).toBe(true)
  })

  // al final: la cuota agotada bloquea la fuente unos segundos
  test('infra: la cuota agotada de mnemonic sale como aviso con su espera, no como error', async ({ page, api }) => {
    await seed(api, graphId, [{ type: 'rastro.DNSName', value: 'quota.example' }])
    await openGraph(page, caseId, graphId)
    // la ejecución termina (sus jobs, fallidos o no, han acabado); la cuota es una línea de aviso con su espera
    await runTransform(page, 'quota.example', 'Historial DNS (mnemonic)')
    const line = page.getByRole('region', { name: 'Salida de transforms' }).locator('[data-retry-after]')
    await expect(line).toBeVisible()
    await expect(line).toContainText('cuota agotada en infra.mnemonic')
    expect(Number(await line.getAttribute('data-retry-after'))).toBeGreaterThan(0)
  })
})
