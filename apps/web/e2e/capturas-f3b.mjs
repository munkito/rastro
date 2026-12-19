// Verificación de F3b con capturas (docs/capturas/F3b/): «Ver por» con métricas, sobre el grafo de
// ejemplo de F3a. Crea (o recrea) el caso «Verificación F3b» con un grafo de dominios
// reservados para documentación (example.com/.org, 192.0.2.0/24). No sale a Internet.
//
// Uso (desde apps/web, con la pila en marcha):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f3b.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F3b')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F3b'

const browser = await chromium.launch({ args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] })
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
page.on('response', (r) => r.status() === 404 && errors.push(`404 ${new URL(r.url()).pathname}`))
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
      name: NAME, description: 'Caso de ejemplo para verificar las métricas del grafo de F3b.',
      purpose: 'Comprobar selección, caminos, filtros y layouts con datos de documentación', legal_basis: 'internal_security',
      balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F3b'],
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

// 1. «Ver por» → importancia (PageRank), con su leyenda
const viewBy = async (name) => {
  await page.getByRole('button', { name: 'Ver por', exact: true }).click()
  await page.getByRole('menuitemradio', { name }).click()
  await page.keyboard.press('Escape')
  await page.getByRole('region', { name: `Leyenda: ${name}` }).waitFor()
  await page.getByText('Calculando…').waitFor({ state: 'detached' }).catch(() => undefined)
  await fit()
}
await viewBy('Importancia (PageRank)')
await shot('01-pagerank.png')

// 2. Comunidades
await viewBy('Comunidades')
await shot('02-comunidades.png')

// 3. Menú abierto
await page.getByRole('button', { name: 'Ver por', exact: true }).click()
await shot('03-menu-ver-por.png')
await page.keyboard.press('Escape')

// 4. Tema oscuro con intermediación
await page.getByRole('button', { name: 'Cambiar a tema oscuro' }).click()
await viewBy('Intermediación')
await shot('04-intermediacion-oscuro.png')

// 5. «Buscar» en todos los casos (vuelve al tema claro)
await page.getByRole('button', { name: 'Cambiar a tema claro' }).click()
await page.getByRole('link', { name: 'Buscar' }).click()
await page.getByLabel('Valor que buscas').fill('api.example')
await page.getByRole('button', { name: 'Buscar' }).click()
await page.getByRole('link', { name: /api\.example\.com/ }).first().waitFor()
await shot('05-buscar.png')

// 6. El resultado abre su grafo con la entidad seleccionada y centrada
await page.getByRole('link', { name: /api\.example\.com/ }).first().click()
await page.getByRole('toolbar').waitFor()
await page.waitForTimeout(1500)
await shot('06-buscar-abre-entidad.png')

// 7. Colecciones: un segundo grafo con 40 IP que cuelgan del mismo dominio de servicio
const gid2 = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Hosting compartido' } }), 'grafo 2')).id
const E2 = [{ tmp_id: 'h', type_id: 'rastro.Domain', value: 'hosting.example.net', x: 0, y: 0 }, { tmp_id: 'o', type_id: 'rastro.Organization', value: 'Example Hosting', x: -200, y: 0 }]
for (let i = 0; i < 40; i++) E2.push({ tmp_id: `ip${i}`, type_id: 'rastro.IPv4Address', value: `203.0.113.${i + 1}`, x: Math.round(Math.random() * 600 - 300), y: Math.round(Math.random() * 400 + 100) })
for (const u of ['abuse', 'noc']) E2.push({ tmp_id: u, type_id: 'rastro.EmailAddress', value: `${u}@example.net`, x: 200, y: -100 })
await ok(await req.post(`/api/graphs/${gid2}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: randomUUID(), type: 'add_entities', payload: { entities: E2 } }] } }), 'entidades 2')
const st2 = await ok(await req.get(`/api/graphs/${gid2}/state`), 'estado 2')
const id2 = Object.fromEntries(st2.entities.map((e) => [e.value, e.id]))
const L2 = [['Example Hosting', 'hosting.example.net'], ['hosting.example.net', 'abuse@example.net'], ['hosting.example.net', 'noc@example.net']]
for (let i = 0; i < 40; i++) L2.push(['hosting.example.net', `203.0.113.${i + 1}`])
await ok(await req.post(`/api/graphs/${gid2}/ops`, { headers: CSRF, data: { base_version: st2.version, ops: [{ op_id: randomUUID(), type: 'add_links', payload: { links: L2.map(([a, b], i) => ({ tmp_id: `l${i}`, source_id: id2[a], target_id: id2[b] })) } }] } }), 'enlaces 2')
await page.goto(`/cases/${caso.id}/graphs/${gid2}`)
await page.getByRole('toolbar').waitFor()
await page.waitForTimeout(1500)
await page.getByRole('button', { name: 'Distribuir' }).click()
await page.getByRole('menuitem', { name: 'Orgánico' }).click()
await status(page).getByText(/entidades colocadas/).waitFor({ timeout: 30000 })
await fit()
await shot('07-coleccion.png')

// 8. Abrir la colección: su panel con los miembros
await click('40 × Dirección IPv4')
await page.getByRole('heading', { name: /^40 × Dirección IPv4/ }).waitFor()
await shot('08-coleccion-panel.png')

// 9. Desagrupar todo
await page.getByRole('button', { name: 'Desagrupar todo' }).click()
await page.waitForTimeout(800)
await fit()
await shot('09-coleccion-desagrupada.png')

console.log(errors.length ? `ERRORES:\n${errors.join('\n')}` : 'sin errores en la página')
await browser.close()
