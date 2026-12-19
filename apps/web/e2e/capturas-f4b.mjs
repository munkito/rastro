// Verificación de F4b con capturas (docs/capturas/F4b/): diálogos de imagen e informe (claro, oscuro y 375 px), la
// imagen PNG que sale y las dos primeras páginas del informe PDF. Crea el caso «Verificación F4b» (datos de
// documentación: *.example y 192.0.2.0/24, 198.51.100.0/24) y lo borra al terminar. No sale a Internet.
//
// Uso (desde apps/web, con la pila en marcha y `pdftoppm` instalado):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f4b.mjs
import { chromium } from 'playwright-core'
import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F4b')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F4b'

const browser = await chromium.launch({ args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] })
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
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
const fromMenu = async (item) => {
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menuitem', { name: item }).click()
}
const download = async (start, file) => {
  const waiting = page.waitForEvent('download', { timeout: 120_000 })
  await start()
  const dl = await waiting
  await dl.saveAs(file)
  return file
}

try {
  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para verificar la imagen y los informes de F4b.',
        purpose: 'Comprobar la imagen del grafo y el informe con datos de documentación', legal_basis: 'internal_security',
        balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F4b'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Infraestructura de ejemplo' } }), 'grafo')).id
  const hosts = ['www', 'mail', 'vpn', 'api', 'portal', 'cdn']
  const entities = [
    { tmp_id: 'org', type_id: 'rastro.Organization', value: 'Acme Ejemplo S.A.', x: -320, y: 0 },
    { tmp_id: 'dom', type_id: 'rastro.Domain', value: 'acme.example', x: -120, y: 0, note: 'Dominio principal.', bookmark: 'red' },
    ...hosts.map((h, i) => ({ tmp_id: `h${i}`, type_id: 'rastro.Domain', value: `${h}.acme.example`, x: 80, y: (i - 2.5) * 90 })),
    ...hosts.map((h, i) => ({ tmp_id: `ip${i}`, type_id: 'rastro.IPv4Address', value: `${i % 2 ? '198.51.100' : '192.0.2'}.${10 + i}`, x: 300, y: (i - 2.5) * 90 })),
  ]
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } }), 'entidades')
  const st = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const links = [
    { tmp_id: 'l-org', source_id: id['Acme Ejemplo S.A.'], target_id: id['acme.example'], label: 'registra' },
    ...hosts.map((h, i) => ({ tmp_id: `l-d${i}`, source_id: id['acme.example'], target_id: id[`${h}.acme.example`] })),
    ...hosts.map((h, i) => ({ tmp_id: `l-i${i}`, source_id: id[`${h}.acme.example`], target_id: id[`${i % 2 ? '198.51.100' : '192.0.2'}.${10 + i}`], label: 'resuelve a' })),
  ]
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: st.version, ops: [{ op_id: crypto.randomUUID(), type: 'add_links', payload: { links } }] } }), 'enlaces')

  await page.goto(`/cases/${caso.id}/graphs/${gid}`)
  await page.getByRole('toolbar').waitFor()
  await page.locator('[data-graph-canvas] canvas').first().waitFor()
  await page.waitForTimeout(1500)

  // 01 menú Archivo con «Imagen» e informe
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menu', { name: 'Archivo' }).waitFor()
  await shot('01-menu-archivo.png')
  await page.keyboard.press('Escape')

  // 02 diálogo de imagen y 03 la imagen que sale (PNG con leyenda)
  await fromMenu('Exportar imagen…')
  const img = page.getByRole('dialog', { name: 'Exportar imagen' })
  await img.getByRole('checkbox', { name: 'Añadir leyenda' }).check()
  await shot('02-dialogo-imagen.png')
  await download(() => img.getByRole('button', { name: 'Exportar' }).click(), path.join(OUT, '03-imagen-grafo.png'))
  console.log('imagen 03-imagen-grafo.png')

  // 04 diálogo del informe y 05-06 páginas del PDF
  await fromMenu('Generar informe…')
  const rep = page.getByRole('dialog', { name: 'Generar informe' })
  await rep.waitFor()
  await shot('04-dialogo-informe.png')
  const pdf = await download(() => rep.getByRole('button', { name: 'Generar' }).click(), path.join(mkdtempSync(path.join(tmpdir(), 'rastro-f4b-')), 'informe-ejemplo.pdf'))
  execFileSync('pdftoppm', ['-png', '-r', '80', '-f', '1', '-l', '2', pdf, path.join(OUT, 'informe-pagina')])
  console.log('páginas del PDF: informe-pagina-1.png, informe-pagina-2.png')

  // 07 diálogo del informe en oscuro
  await page.getByRole('button', { name: 'Cambiar a tema oscuro' }).click()
  await fromMenu('Generar informe…')
  await shot('07-dialogo-informe-oscuro.png')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Cambiar a tema claro' }).click()

  // 08 diálogo del informe a 375 px
  await page.setViewportSize({ width: 375, height: 667 })
  await page.reload()
  await page.getByRole('toolbar').waitFor()
  await page.getByRole('toolbar').getByRole('button', { name: 'Más acciones' }).click()
  await fromMenu('Generar informe…')
  await shot('08-dialogo-informe-375.png')
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  console.log(wide ? 'AVISO: hay desplazamiento horizontal a 375 px' : 'sin desplazamiento horizontal a 375 px')
} finally {
  await removeCase()
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
