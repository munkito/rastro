// Capturas de F6 (docs/capturas/F6/): servidor remoto de ejemplo con «Probar conexión» y manifiesto leído, menú de
// transforms con el icono activo/pasivo y la marca «remoto», y el grafo tras correo → dominio. Registra el servidor
// remoto «ejemplo_f6» y crea el caso «Verificación F6» (datos de documentación: *.example) y borra ambos al terminar.
// Los transforms de las capturas no salen a Internet (el remoto es el de plugins/examples/remote; correo → dominio es local).
//
// Requisitos: la pila en marcha con el servidor `remote-example` (perfil `examples`) y su subred en RASTRO_EGRESS_ALLOW
// en api y worker (plugins/examples/README.md).
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… RASTRO_E2E_REMOTE_TOKEN=… [RASTRO_E2E_REMOTE_URL=http://remote-example:8090] \
//     node e2e/capturas-f6.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
const TOKEN = process.env.RASTRO_E2E_REMOTE_TOKEN
const REMOTE_URL = process.env.RASTRO_E2E_REMOTE_URL ?? 'http://remote-example:8090'
if (!USER || !PASSWORD || !TOKEN) throw new Error('Faltan RASTRO_E2E_USER, RASTRO_E2E_PASSWORD y RASTRO_E2E_REMOTE_TOKEN')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F6')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F6'
const SERVER = 'ejemplo_f6'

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
  return r.status() === 204 ? null : r.json()
}
const shot = async (name) => {
  await page.waitForTimeout(600)
  await page.screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const removeCase = async () => {
  for (const c of await ok(await req.get('/api/cases', { params: { limit: '500' } }), 'casos'))
    if (c.name === NAME) await req.delete(`/api/cases/${c.id}`, { headers: CSRF, params: { confirm: c.name } })
}
const removeServer = async () => {
  for (const s of await ok(await req.get('/api/admin/remote-servers'), 'servidores'))
    if (s.name === SERVER) await ok(await req.delete(`/api/admin/remote-servers/${s.id}`, { headers: CSRF }), 'borrar servidor')
}
const rightClick = async (label) => {
  const canvas = page.locator('[data-graph-canvas]')
  await canvas.focus()
  await page.keyboard.press('Shift+F')
  const box = await canvas.boundingBox()
  let p = null
  const inside = (q) => Boolean(q && q.x > 8 && q.y > 8 && q.x < box.width - 8 && q.y < box.height - 8)
  const deadline = Date.now() + 15_000
  while (!inside((p = await page.evaluate((v) => window.__rastro.screenOf(v), label)))) {
    if (Date.now() > deadline) throw new Error(`entidad fuera de vista: ${label}`)
    await page.waitForTimeout(250)
  }
  await page.mouse.click(box.x + p.x, box.y + p.y, { button: 'right' })
}

try {
  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  await removeServer()

  // (a) Extensiones → Servidores remotos: alta, lectura del manifiesto y «Probar conexión»
  const server = await ok(await req.post('/api/admin/remote-servers', { headers: CSRF, data: { name: SERVER, kind: 'rastro', url: REMOTE_URL, token: TOKEN } }), 'alta del servidor')
  await page.goto('/admin/extensions')
  const row = page.getByRole('row').filter({ hasText: SERVER })
  await row.waitFor()
  await row.getByRole('button', { name: /Leer manifiesto/ }).click()
  const grab = async () => {
    await page.waitForTimeout(600)
    const d = page.getByRole('dialog')
    return { img: await page.screenshot(), box: await d.boundingBox() }
  }
  const dlg = page.getByRole('dialog')
  await dlg.waitFor()
  const manifest = await grab()
  await dlg.getByRole('button', { name: 'Cerrar', exact: true }).click()
  await row.getByRole('button', { name: /Probar conexión/ }).click()
  await page.getByRole('dialog', { name: /Prueba de/ }).waitFor()
  const test = await grab()
  await page.getByRole('dialog').getByRole('button', { name: 'Cerrar', exact: true }).click()
  // Los dos resultados son diálogos distintos: se juntan en una sola imagen, el de «Probar conexión» recortado
  // y colocado bajo el del manifiesto (mismas capturas reales del navegador, sin retoque).
  const b64 = (x) => 'data:image/png;base64,' + x.img.toString('base64')
  const cut = test.box
  const comp = await ctx.newPage()
  await comp.setViewportSize({ width: 1360, height: 860 })
  await comp.setContent(`<body style="margin:0;position:relative;width:1360px;height:860px;overflow:hidden">
    <img src="${b64(manifest)}" style="width:1360px;height:860px;position:absolute;left:0;top:0">
    <div style="position:absolute;left:${cut.x}px;top:${manifest.box.y + manifest.box.height + 16}px;width:${cut.width}px;height:${cut.height}px;overflow:hidden;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.4)">
      <img src="${b64(test)}" style="width:1360px;height:860px;position:absolute;left:${-cut.x}px;top:${-cut.y}px"></div></body>`)
  await comp.waitForTimeout(300)
  await comp.screenshot({ path: path.join(OUT, 'remoto-probar-conexion.png') })
  await comp.close()
  console.log('captura remoto-probar-conexion.png')

  // caso y grafo con un dominio, dos correos y un texto
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para verificar las capturas de F6.',
        purpose: 'Comprobar el menú de transforms remotos y correo → dominio con datos de documentación', legal_basis: 'internal_security',
        balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F6'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Remotos y correo' } }), 'grafo')).id
  const entities = [
    { tmp_id: 'org', type_id: 'rastro.Organization', value: 'Acme Ejemplo S.A.', x: -260, y: 0 },
    { tmp_id: 'dom', type_id: 'rastro.Domain', value: 'acme.example', x: 0, y: 0 },
    { tmp_id: 'm1', type_id: 'rastro.EmailAddress', value: 'contacto@acme.example', x: -260, y: -140 },
    { tmp_id: 'm2', type_id: 'rastro.EmailAddress', value: 'prensa@acme.example', x: -260, y: 140 },
    { tmp_id: 'm3', type_id: 'rastro.EmailAddress', value: 'soporte@ejemplo.example', x: 260, y: 140 },
  ]
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } }), 'entidades')
  await page.goto(`/cases/${caso.id}/graphs/${gid}`)
  await page.getByRole('toolbar').waitFor()
  await page.locator('[data-graph-canvas] canvas').first().waitFor()
  await page.waitForTimeout(1500)

  // (b) menú de transforms de un dominio: indicador activo/pasivo y marca «remoto»
  await rightClick('acme.example')
  const menu = page.getByRole('menu').first()
  await menu.waitFor()
  const remote = menu.getByRole('menuitem').filter({ hasText: 'remoto' }).first()
  await remote.waitFor()
  await remote.evaluate((el) => el.scrollIntoView({ block: 'center' }))
  await shot('menu-transforms-remoto.png')
  await page.keyboard.press('Escape')

  // (c) correo → dominio sobre los tres correos
  for (const mail of ['contacto@acme.example', 'prensa@acme.example', 'soporte@ejemplo.example']) {
    await rightClick(mail)
    await page.getByRole('menu').first().getByRole('menuitem', { name: /Dominio del correo/ }).click()
    await page.waitForTimeout(800)
  }
  const out = page.getByRole('region', { name: 'Salida de transforms' })
  await out.getByText('Terminada').nth(2).waitFor({ timeout: 45_000 })
  await page.waitForTimeout(1500)
  await page.locator('[data-graph-canvas]').focus()
  await page.keyboard.press('Shift+F')
  await shot('correo-a-dominio.png')
  void server
} finally {
  await removeCase().catch((e) => console.log('limpieza del caso:', String(e)))
  await removeServer().catch((e) => console.log('limpieza del servidor:', String(e)))
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
