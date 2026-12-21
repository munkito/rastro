// Capturas de F5 (docs/capturas/F5/): lista de machines, editor YAML con un error en línea, panel de ejecución a
// mitad de camino (colores de los pasos) y la pregunta de la machine. Crea el caso «Verificación F5» con el dominio
// de documentación `empresa.example`, lanza «Huella de dominio» y borra el caso al terminar. No guarda nada más.
//
// Requisitos: la pila en marcha con el worker del E2E (fuentes simuladas y barrido cada 2 s):
//   docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --wait sources-stub worker
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f5.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F5')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F5'
const DOMAIN = 'empresa.example'
const BAD_YAML = `display_name: Mi machine
input: rastro.Domain
steps:
  - run: core.dns.domain_to_ipv4
  - run: core.dns.no_existe
  - filter: {where: "value =="}
`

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

  // (a) la lista de machines: las cinco de ejemplo, con sus requisitos y su disponibilidad
  await page.goto('/machines')
  await page.getByRole('row').filter({ hasText: 'Huella de dominio' }).waitFor()
  await shot('machines-lista.png')

  // (b) el editor con un transform que no existe y una expresión rota: marcas en línea y lista de problemas
  await page.goto('/machines/new')
  const editor = page.locator('.cm-content')
  await editor.waitFor()
  await editor.click()
  await page.keyboard.press('Control+A')
  await page.keyboard.press('Delete')
  await page.keyboard.insertText(BAD_YAML)
  await page.locator('.cm-problem').first().waitFor({ timeout: 15_000 })
  await shot('machines-editor-error.png')

  // caso y grafo con un dominio
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para verificar las capturas de F5.',
        purpose: 'Comprobar la ejecución de machines con datos de documentación', legal_basis: 'internal_security',
        balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F5'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Huella' } }), 'grafo')).id
  const entities = [{ tmp_id: 'dom', type_id: 'rastro.Domain', value: DOMAIN, x: 0, y: 0 }]
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } }), 'entidades')
  await page.goto(`/cases/${caso.id}/graphs/${gid}`)
  await page.getByRole('toolbar').waitFor()
  await page.locator('[data-graph-canvas] canvas').first().waitFor()
  await page.waitForTimeout(1500)

  // lanzar «Huella de dominio» desde el menú contextual (aceptando los avisos y confirmando los pasos)
  await rightClick(DOMAIN)
  await page.getByRole('menu').getByRole('group', { name: 'Machines' }).getByRole('menuitem', { name: /Huella de dominio/ }).click()
  const launch = page.getByRole('dialog', { name: 'Lanzar machine' })
  await launch.waitFor()
  const accept = launch.getByRole('checkbox', { name: 'Acepto los avisos de las fuentes' })
  if (await accept.isVisible()) await accept.check()
  await launch.getByRole('checkbox', { name: /Confirmo ahora los pasos/ }).check()
  await launch.getByRole('button', { name: 'Lanzar machine' }).click()

  // (c) la pregunta del RDAP: se abre sola al llegar al paso 6
  const prompt = page.getByRole('dialog', { name: 'La machine espera tu respuesta' })
  await prompt.waitFor({ timeout: 90_000 })
  await shot('machines-pregunta.png')

  // (d) el panel a mitad de camino: pasos hechos, el que espera y los que faltan (Escape cierra la pregunta sin responder)
  await page.keyboard.press('Escape')
  await prompt.waitFor({ state: 'hidden' })
  await page.getByRole('region', { name: 'Huella de dominio' }).getByRole('list', { name: 'Pasos de la machine' }).waitFor()
  await shot('machines-ejecucion.png')

  // se detiene la machine para no dejar el RDAP en el grafo antes de borrar el caso
  await page.getByRole('region', { name: 'Huella de dominio' }).getByRole('button', { name: 'Cancelar machine' }).click()
  await page.getByRole('button', { name: 'Sí, cancelar' }).click()
  await page.getByText('Cancelada', { exact: true }).first().waitFor({ timeout: 30_000 })
} finally {
  await removeCase().catch((e) => console.log('limpieza del caso:', String(e)))
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
