// Capturas de F6c (docs/capturas/F6c/): el panel «Datos de esta entidad» de un dominio (claro y oscuro) y el diálogo
// «Consultar esta entidad». Los datos son de documentación (example.com) y se escriben en el grafo: el guion no lanza
// ninguna consulta a una fuente. Al acabar borra el caso que creó.
//
// Requisitos: la pila en marcha y una cuenta de administración.
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f6c.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F6c')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Capturas F6c'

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
  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para las capturas de F6c.', purpose: 'Mostrar el detalle por tipo con datos de documentación',
        legal_basis: 'internal_security', balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['F6c'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Detalle por tipo' } }), 'grafo')).id
  const seed = [
    ['rastro.Domain', 'example.com', { registrar: 'Registrador de Ejemplo, S.L.', registered_at: '1995-08-14', expires_at: '2027-08-13' }],
    ['rastro.NSRecord', 'a.iana-servers.net', {}],
    ['rastro.NSRecord', 'b.iana-servers.net', {}],
    ['rastro.IPv4Address', '192.0.2.10', {}],
    ['rastro.IPv4Address', '192.0.2.11', {}],
    ['rastro.MXRecord', 'mail.example.com', {}],
    ['rastro.Phrase', 'v=spf1 -all', {}],
    ['rastro.DNSName', 'www.example.com', { first_seen: '2019-03-01', last_seen: '2026-11-30' }],
    ['rastro.DNSName', 'api.example.com', { first_seen: '2021-06-10', last_seen: '2026-12-01' }],
  ]
  const entities = seed.map(([type_id, value, properties], i) => ({ tmp_id: `t${i}`, type_id, value, properties, x: i ? Math.round(450 * Math.cos((2 * Math.PI * i) / 8)) : 0, y: i ? Math.round(450 * Math.sin((2 * Math.PI * i) / 8)) : 0 }))
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [op('add_entities', { entities })] } }), 'entidades')
  const st = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado')
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const label = { NSRecord: 'NS', IPv4Address: 'A', Phrase: 'TXT' }
  const links = seed.slice(1).map(([type_id, value], i) => {
    const short = type_id.split('.')[1]
    const [source_id, target_id] = short === 'DNSName' ? [id[value], id['example.com']] : [id['example.com'], id[value]]
    return { tmp_id: `l${i}`, source_id, target_id, label: label[short] ?? '' }
  })
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: st.version, ops: [op('add_links', { links })] } }), 'enlaces')

  for (const theme of ['light', 'dark']) {
    await page.addInitScript((t) => localStorage.setItem('rastro_theme', t), theme)
    await page.goto(`/cases/${caso.id}/graphs/${gid}`)
    await page.locator('[data-graph-canvas] canvas').first().waitFor()
    await select('example.com')
    await page.getByText('Datos de esta entidad').waitFor()
    await page.getByText('Datos de esta entidad').scrollIntoViewIfNeeded()
    await shot(`detalle-dominio-${theme === 'light' ? 'claro' : 'oscuro'}.png`)
  }

  await page.getByRole('button', { name: 'Consultar esta entidad' }).click()
  await page.getByRole('dialog').waitFor()
  await shot('consultar-entidad-dialogo.png')
  await page.keyboard.press('Escape')
} finally {
  await removeCase().catch(() => {})
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
