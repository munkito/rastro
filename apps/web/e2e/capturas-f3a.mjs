// Verificación de F3a con capturas (docs/capturas/F3a/): menú «Analizar», camino más corto,
// búsqueda, filtros y layouts. Crea (o recrea) el caso «Verificación F3a» con un grafo de dominios
// reservados para documentación (example.com/.org, 192.0.2.0/24). No sale a Internet.
//
// Uso (desde apps/web, con la pila en marcha):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f3a.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F3a')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F3a'

const browser = await chromium.launch({ args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] })
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const req = ctx.request
const ok = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.status() === 204 ? null : r.json()
}
const shot = async (name) => {
  await page.waitForTimeout(600)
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
      name: NAME, description: 'Caso de ejemplo para verificar el análisis del grafo de F3a.',
      purpose: 'Comprobar selección, caminos, filtros y layouts con datos de documentación', legal_basis: 'internal_security',
      balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F3a'],
    },
  }),
  'crear caso',
)
const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Infraestructura de example.com' } }), 'grafo')).id

// Árbol: dominio → subdominios → IPs; correos y organización colgando; un segundo dominio aparte.
const E = []
const add = (type, value) => (E.push({ tmp_id: `t${E.length}`, type_id: `rastro.${type}`, value, x: Math.round(Math.random() * 900 - 450), y: Math.round(Math.random() * 600 - 300) }), value)
const L = []
const link = (a, b) => L.push([a, b])
const root = add('Domain', 'example.com')
const org = add('Organization', 'Example Org')
link(org, root)
;['www', 'mail', 'api', 'vpn', 'cdn', 'dev'].forEach((s, i) => {
  const d = add('Domain', `${s}.example.com`)
  link(root, d)
  for (let k = 0; k < (i % 3) + 1; k++) link(d, add('IPv4Address', `192.0.2.${i * 10 + k + 1}`))
})
;['admin', 'soporte', 'facturas'].forEach((u) => link(root, add('EmailAddress', `${u}@example.com`)))
const other = add('Domain', 'example.org')
link(other, add('IPv4Address', '198.51.100.7'))
link(other, add('EmailAddress', 'info@example.org'))
link('192.0.2.11', '198.51.100.7') // une los dos dominios por una IP compartida

await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: randomUUID(), type: 'add_entities', payload: { entities: E } }] } }), 'entidades')
const state = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')
const id = Object.fromEntries(state.entities.map((e) => [e.value, e.id]))
const links = L.map(([a, b], i) => ({ tmp_id: `l${i}`, source_id: id[a], target_id: id[b] }))
await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: state.version, ops: [{ op_id: randomUUID(), type: 'add_links', payload: { links } }] } }), 'enlaces')

const status = (p) => p.getByRole('group', { name: 'Estado del análisis' })
const canvas = () => page.locator('[data-graph-canvas]')
async function click(value, modifiers = []) {
  const b = await canvas().boundingBox()
  let p = null
  for (let i = 0; i < 60 && !p; i++) {
    p = await page.evaluate((v) => window.__rastro.screenOf(v), value)
    if (!p) await page.waitForTimeout(250)
  }
  if (!p) throw new Error(`no está ${value}`)
  // page.mouse.click no admite modificadores: se pulsan aparte
  for (const m of modifiers) await page.keyboard.down(m)
  await page.mouse.click(b.x + p.x, b.y + p.y)
  for (const m of modifiers) await page.keyboard.up(m)
}
const fit = async () => {
  await canvas().focus()
  await page.keyboard.press('Shift+F')
  await page.waitForTimeout(700)
}

await page.goto(`/cases/${caso.id}/graphs/${gid}`)
await page.getByRole('toolbar').waitFor()
await page.waitForTimeout(1500)

// 1. Layout jerárquico (todo el grafo) y deshacer de una vez
await page.getByRole('button', { name: 'Distribuir' }).click()
await page.getByRole('menuitem', { name: 'Jerárquico' }).click()
await status(page).getByText(/entidades colocadas/).waitFor({ timeout: 30000 })
await fit()
await shot('01-jerarquico.png')

// 2. Menú «Analizar» con una entidad seleccionada
await click('example.com')
await page.getByRole('button', { name: 'Analizar' }).click()
await shot('02-menu-analizar.png')
await page.getByRole('menuitem', { name: 'Hijos' }).click()
await status(page).getByText(/entidades seleccionadas/).waitFor()

// 3. Camino más corto entre example.org y admin@example.com
await click('example.org')
await click('admin@example.com', ['Control'])
await page.getByRole('button', { name: 'Analizar' }).click()
await page.getByRole('menuitem', { name: 'Camino más corto entre las 2 seleccionadas' }).click()
await status(page).getByText(/Camino de \d+ saltos resaltado/).waitFor()
await status(page).getByRole('button', { name: 'Ver los saltos' }).click()
await shot('03-camino.png')
await page.getByRole('button', { name: 'Quitar el resaltado' }).click()

// 4. Búsqueda en el grafo (sin distinguir mayúsculas ni acentos)
await canvas().focus()
await page.keyboard.press('Control+f')
await page.getByRole('searchbox', { name: 'Buscar en el grafo' }).fill('MAIL')
await page.waitForTimeout(400)
await page.keyboard.press('Enter')
await shot('04-busqueda.png')
await page.keyboard.press('Escape')

// 5. Filtro: direcciones IPv4 → ocultar el resto
await canvas().focus()
await page.keyboard.press('Control+Shift+F')
await page.getByLabel('Tipo (condición 1)').waitFor()
await shot('05-filtro.png')
await page.getByLabel('Tipo (condición 1)').selectOption({ label: 'Dirección IPv4' }).catch(async () => {
  const opts = await page.getByLabel('Tipo (condición 1)').locator('option').allTextContents()
  await page.getByLabel('Tipo (condición 1)').selectOption({ label: opts.find((o) => /IPv4/.test(o)) })
})
await page.getByRole('button', { name: 'Aislar' }).click()
await fit()
await shot('06-aislado.png')
await page.getByRole('button', { name: 'Mostrar todo' }).click()

// 7. Orgánico y tema claro
await page.getByRole('button', { name: 'Distribuir' }).click()
await page.getByRole('menuitem', { name: 'Orgánico' }).click()
await status(page).getByText(/entidades colocadas/).waitFor({ timeout: 30000 })
await fit()
await shot('07-organico.png')

console.log(errors.length ? `ERRORES:\n${errors.join('\n')}` : 'sin errores en la página')
await browser.close()
