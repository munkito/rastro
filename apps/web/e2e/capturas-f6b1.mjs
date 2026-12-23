// Capturas de F6b-1 (docs/capturas/F6b-1/): la administración de conjuntos de datos (clara y oscura), la atribución
// del BOE en la procedencia de un resultado del BORME, la «posible coincidencia» de sanciones y la línea de cuota
// agotada. Crea el caso «Verificación F6b-1» con datos de documentación y nombres inventados y lo borra al terminar.
//
// Requisitos: la pila E2E con las fuentes simuladas y RASTRO_CONTACT_EMAIL (la cuenta debe ser de administración):
//   docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --wait sources-stub worker api
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f6b1.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F6b-1')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F6b-1'
const BOE = /Agencia Estatal Boletín Oficial del Estado/

const browser = await chromium.launch({ args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] })
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const req = ctx.request
const ok = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.status() === 204 || r.status() === 202 ? null : r.json()
}
const shot = async (name) => {
  await page.waitForTimeout(700)
  await page.screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const removeCase = async () => {
  for (const c of await ok(await req.get('/api/cases', { params: { limit: '500' } }), 'casos'))
    if (c.name === NAME) await req.delete(`/api/cases/${c.id}`, { headers: CSRF, params: { confirm: c.name } })
}
const switchedOn = new Set() // los que encendió este guion: vuelven apagados al acabar (BORME, Q1)
const download = async (id, enable = false) => {
  const was = (await ok(await req.get(`/api/admin/datasets/${id}`), id)).enabled
  if (enable && !was) switchedOn.add(id)
  if (enable && !was) await ok(await req.patch(`/api/admin/datasets/${id}`, { headers: CSRF, data: { enabled: true } }), `encender ${id}`)
  const before = (await ok(await req.get(`/api/admin/datasets/${id}`), id)).last_success_at
  for (let i = 0; i < 12; i++) {
    const r = await req.post(`/api/admin/datasets/${id}/refresh`, { headers: CSRF })
    if (r.status() === 202) break
    await page.waitForTimeout(5000)
  }
  for (let i = 0; i < 80; i++) {
    const d = await ok(await req.get(`/api/admin/datasets/${id}`), id)
    if (d.state === 'ok' && d.last_success_at !== before && d.records > 0) return
    await page.waitForTimeout(1500)
  }
  throw new Error(`el conjunto ${id} no se descargó`)
}
const rightClick = async (label) => {
  const canvas = page.locator('[data-graph-canvas]')
  await canvas.focus()
  await page.keyboard.press('Shift+F')
  const box = await canvas.boundingBox()
  let p = null
  for (let i = 0; i < 40 && !p; i++) {
    p = await page.evaluate((v) => window.__rastro.screenOf(v), label)
    if (!p) await page.waitForTimeout(400)
  }
  if (!p) throw new Error(`${label} no está en el lienzo`)
  await page.mouse.click(box.x + p.x, box.y + p.y, { button: 'right' })
}
const run = async (label, name, disclaimer = false) => {
  await rightClick(label)
  const menu = page.getByRole('menu')
  await menu.waitFor()
  await page.getByRole('searchbox', { name: 'Buscar transform' }).fill(name)
  await menu.getByRole('menuitem', { name }).click()
  if (disclaimer) {
    const accept = page.getByRole('button', { name: 'Aceptar y ejecutar' })
    if (await accept.waitFor({ state: 'visible', timeout: 4000 }).then(() => true, () => false)) await accept.click()
  }
  if (await menu.isVisible()) await page.keyboard.press('Escape')
  const row = page.getByRole('region', { name: 'Salida de transforms' }).getByRole('listitem').filter({ hasText: name }).first()
  await row.getByText(/^(Terminada|Con error)$/).waitFor({ timeout: 60000 })
}

try {
  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  for (const id of ['infra.tor_exits', 'vulns.kev', 'registries.sec_tickers', 'sanctions.eu_fsf', 'sanctions.ofac_sdn', 'sanctions.ofac_cons', 'sanctions.un_sc']) await download(id)
  await download('registries.borme', true)

  // (a) administración de conjuntos, en claro y en oscuro
  for (const theme of ['light', 'dark']) {
    await page.addInitScript((t) => localStorage.setItem('rastro_theme', t), theme)
    await page.goto('/admin/datasets')
    await page.getByRole('heading', { name: 'Conjuntos de datos' }).waitFor()
    await page.getByRole('row').filter({ hasText: 'infra.tor_exits' }).getByText('Al día').waitFor()
    await shot(`conjuntos-${theme === 'light' ? 'claro' : 'oscuro'}.png`)
  }

  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para verificar las capturas de F6b-1.', purpose: 'Comprobar los paquetes nuevos con datos de documentación',
        legal_basis: 'internal_security', balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F6b-1'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Paquetes nuevos' } }), 'grafo')).id
  const seed = [['rastro.Organization', 'Ejemplo E2E Holding SL'], ['rastro.Person', 'Pérez García, Ana'], ['rastro.DNSName', 'quota.example']]
  const entities = seed.map(([type_id, value], i) => ({ tmp_id: `t${i}`, type_id, value, x: i * 700, y: 0 }))
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } }), 'entidades')
  await page.goto(`/cases/${caso.id}/graphs/${gid}`)
  await page.locator('[data-graph-canvas] canvas').first().waitFor()

  // (b) BORME: procedencia con la atribución del BOE
  await run('Ejemplo E2E Holding SL', 'Cargos y actos del BORME de la empresa', true)
  const state = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')
  const person = state.entities.find((e) => e.type_id === 'rastro.Person' && e.value !== 'Pérez García, Ana')
  if (!person) throw new Error('el BORME no devolvió ninguna persona')
  await rightClick(person.value)
  await page.keyboard.press('Escape')
  await page.getByRole('complementary', { name: 'Detalle' }).getByText(BOE).waitFor()
  await shot('borme-procedencia.png')

  // (c) sanciones: posible coincidencia
  await run('Pérez García, Ana', 'Persona en listas de sanciones', true)
  await page.locator('[data-graph-canvas]').focus()
  await page.keyboard.press('Shift+F')
  await shot('sanciones-coincidencia.png')

  // (d) cuota agotada de mnemonic: línea de aviso con su espera
  await run('quota.example', 'Historial DNS (mnemonic)')
  await page.getByRole('region', { name: 'Salida de transforms' }).locator('[data-retry-after]').waitFor()
  await shot('cuota-agotada.png')
} finally {
  for (const id of switchedOn)
    await req.patch(`/api/admin/datasets/${id}`, { headers: CSRF, data: { enabled: false } }).catch(() => {})
  await removeCase().catch((e) => console.log('limpieza del caso:', String(e)))
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
