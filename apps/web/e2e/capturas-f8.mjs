// Capturas de F8 (docs/capturas/F8/): la procedencia de cada dato del panel (uno escrito a mano y otro traído por un
// transform), la auditoría con sus botones de exportar, la lista de casos con su retención y el pie con la licencia y
// el enlace al código (login). Los datos son de documentación (example.com, *.example). El dato traído lo trae RDAP
// (`core.rdap.domain`) de la fuente simulada del E2E: no sale ninguna consulta a Internet. Al acabar borra su caso.
//
// Requisitos: la pila en marcha con las fuentes simuladas y una cuenta de administración:
//   docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --wait sources-stub worker
// y al acabar `docker compose up -d worker` la deja como estaba.
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f8.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F8')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Capturas F8'

const browser = await chromium.launch()
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const req = ctx.request
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const ok = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.status() === 204 || !(await r.text()) ? null : r.json()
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
const op = (type, payload) => ({ op_id: crypto.randomUUID(), type, payload })
const select = async (label) => {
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
  // los enlaces llegan al centro del nodo: se prueba en el centro y alrededor hasta que queda seleccionada la entidad
  for (const [dx, dy] of [[0, 0], [-4, -4], [4, -4], [-4, 4], [4, 4], [0, -6]]) {
    await page.keyboard.press('Escape')
    await page.mouse.click(box.x + p.x + dx, box.y + p.y + dy)
    await page.waitForTimeout(300)
    if ((await page.evaluate(() => window.__rastro.state().selection.length)) === 1) return
  }
  throw new Error(`no se pudo seleccionar ${label}`)
}

try {
  // el login, antes de entrar: el pie dice la licencia y enlaza al código (AGPL-3.0 §13)
  await page.goto('/login')
  await page.getByRole('button').first().waitFor()
  await shot('login-licencia-codigo.png')

  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para las capturas de F8.', purpose: 'Mostrar la procedencia de cada dato',
        legal_basis: 'internal_security', balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['F8'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Procedencia' } }), 'grafo')).id
  const entities = [
    { tmp_id: 't0', type_id: 'rastro.Domain', value: 'example.com', properties: { registrar: 'Registrador de Ejemplo, S.L.', registered_at: '1995-08-14' }, x: 0, y: 0 },
    { tmp_id: 't1', type_id: 'rastro.IPv4Address', value: '192.0.2.10', properties: {}, x: 400, y: 0 },
    { tmp_id: 't2', type_id: 'rastro.Domain', value: 'empresa-ejemplo.example', properties: {}, x: 0, y: 300 },
  ]
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [op('add_entities', { entities })] } }), 'entidades')

  // el dato traído: RDAP sobre empresa-ejemplo.example, con las fuentes simuladas
  const state = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')
  const target = state.entities.find((e) => e.value === 'empresa-ejemplo.example')
  if (!target) throw new Error('no está empresa-ejemplo.example')
  const run = await ok(
    await req.post(`/api/graphs/${gid}/runs`, { headers: CSRF, data: { transform_id: 'core.rdap.domain', entity_ids: [target.id], disclaimer_accepted: true } }),
    'lanzar RDAP',
  )
  let done = null
  for (let i = 0; i < 60 && !done; i++) {
    await page.waitForTimeout(500)
    const r = await ok(await req.get(`/api/runs/${run.id}`), 'ejecución')
    if (r.status !== 'running' && r.status !== 'queued' && r.status !== 'pending') done = r
  }
  if (!done || done.failed) throw new Error(`RDAP no terminó bien: ${JSON.stringify(done?.jobs?.[0] ?? null).slice(0, 300)}`)

  for (const theme of ['light', 'dark']) {
    await page.addInitScript((t) => localStorage.setItem('rastro_theme', t), theme)
    await page.goto(`/cases/${caso.id}/graphs/${gid}`)
    await page.locator('[data-graph-canvas] canvas').first().waitFor()
    await select('example.com')
    await page.getByText('Datos de esta entidad').waitFor()
    await page.getByText('Datos de esta entidad').scrollIntoViewIfNeeded()
    await shot(`procedencia-dato-${theme === 'light' ? 'claro' : 'oscuro'}.png`)
    if (theme === 'light') {
      await select('empresa-ejemplo.example')
      await page.getByText('Datos de esta entidad').waitFor()
      await page.getByText('Datos de esta entidad').scrollIntoViewIfNeeded()
      await shot('procedencia-dato-transform.png')
    }
  }
  await page.addInitScript(() => localStorage.setItem('rastro_theme', 'light'))
  await page.goto('/cases')
  await page.getByText(NAME).first().waitFor()
  await shot('casos-retencion.png')
  await page.goto('/audit')
  await page.getByText('Exportar CSV').first().waitFor()
  await shot('auditoria-exportar.png')
} finally {
  await removeCase().catch(() => {})
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
