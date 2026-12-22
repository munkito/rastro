// Verificación de F2 con capturas (docs/capturas/F2/): menú de transforms, salida en directo,
// procedencia y administración. Crea (o recrea) el caso «Verificación F2» con el dominio example.com
// (reservado para documentación) y ejecuta DNS y RIPEstat reales: necesita salida a Internet.
//
// Uso (desde apps/web, con la pila en marcha):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f2.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F2')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F2'

const browser = await chromium.launch({ args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] })
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
const req = ctx.request
const ok = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.status() === 204 ? null : r.json()
}
const shot = async (name) => {
  await page.waitForTimeout(500)
  await page.screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}

await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
for (const c of await ok(await req.get('/api/cases', { params: { limit: '500' } }), 'casos'))
  if (c.name === NAME) await req.delete(`/api/cases/${c.id}`, { headers: CSRF, params: { confirm: c.name } })
const next = new Date()
next.setFullYear(next.getFullYear() + 1)
const caso = await ok(
  await req.post('/api/cases', {
    headers: CSRF,
    data: {
      name: NAME, description: 'Caso de ejemplo para verificar los transforms de F2.',
      purpose: 'Comprobar el motor de transforms con un dominio de documentación', legal_basis: 'internal_security',
      balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F2'],
    },
  }),
  'crear caso',
)
const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Cadena de example.com' } }), 'grafo')).id
await ok(
  await req.post(`/api/graphs/${gid}/ops`, {
    headers: CSRF,
    data: { base_version: 0, ops: [{ op_id: randomUUID(), type: 'add_entities', payload: { entities: [{ tmp_id: 't', type_id: 'rastro.Domain', value: 'example.com', x: 0, y: 0 }] } }] },
  }),
  'añadir dominio',
)

const canvas = () => page.locator('[data-graph-canvas]')
async function rightClick(value) {
  await canvas().focus()
  await page.keyboard.press('Shift+F')
  await page.waitForTimeout(700)
  const b = await canvas().boundingBox()
  let p = null
  for (let i = 0; i < 60 && !p; i++) {
    p = await page.evaluate((v) => window.__rastro.screenOf(v), value)
    if (!p) await page.waitForTimeout(250)
  }
  if (!p) throw new Error(`no está ${value}`)
  await page.mouse.click(b.x + p.x, b.y + p.y, { button: 'right' })
}
const entities = async () => (await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')).entities
async function until(check, what) {
  for (let i = 0; i < 120; i++) {
    const r = check(await entities())
    if (r) return r
    await page.waitForTimeout(250)
  }
  throw new Error(`no llegó: ${what}`)
}

await page.goto(`/cases/${caso.id}/graphs/${gid}`)
await page.getByRole('toolbar').waitFor()
await rightClick('example.com')
await page.getByRole('menuitem', { name: /A Direcciones IPv4/ }).waitFor()
await shot('01-menu-transforms.png')
await page.getByRole('menuitem', { name: /A Direcciones IPv4/ }).click()
const ip = await until((es) => es.find((e) => e.type_id === 'rastro.IPv4Address')?.value, 'IPv4')
await page.getByRole('region', { name: 'Salida de transforms' }).getByText('Terminada').first().waitFor({ timeout: 45_000 })
await shot('02-resultados-y-salida.png')
await rightClick(ip)
await page.getByRole('menuitem', { name: /^Sistema autónomo de la IP RIPEstat/ }).click()
const as = await until((es) => es.find((e) => e.type_id === 'rastro.AS')?.value, 'AS')
await page.waitForTimeout(1500)
await rightClick(as)
await page.keyboard.press('Escape')
await page.getByRole('complementary', { name: 'Detalle' }).getByText('core.ripestat.ip_to_as', { exact: true }).waitFor()
await shot('03-procedencia-del-as.png')
await page.goto('/admin/transforms')
await page.getByRole('heading', { level: 1 }).waitFor()
await page.waitForTimeout(800)
await shot('04-administracion.png')
await page.setViewportSize({ width: 390, height: 844 })
await page.goto(`/cases/${caso.id}/graphs/${gid}`)
await page.getByRole('toolbar').waitFor()
await page.waitForTimeout(1500)
await shot('05-movil.png')

if (errors.length) console.log('errores de la página:', errors.slice(0, 5))
await browser.close()
