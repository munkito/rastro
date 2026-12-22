// Capturas de F7 (docs/capturas/F7/): tokens de agente (con el secreto enmascarado), el interruptor «Acceso del agente»
// del caso, el diálogo de aprobación de una machine que propone un agente por MCP y la lista de solicitudes.
// Crea el caso «Verificación F7» (dominios `.example` de documentación) y un token propio; al terminar revoca el token
// y borra el caso. Ningún token real aparece en las imágenes: el secreto se sustituye por «rst_pat_…» antes de capturar.
//
// Requisitos: la pila E2E con MCP activo:
//   docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --wait sources-stub worker api
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f7.mjs
import { chromium, request as pwRequest } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F7')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F7'
const TOKEN_NAME = 'Claude Code portátil'
const DOMAINS = ['empresa.example', 'www.empresa.example', 'mail.empresa.example', 'api.empresa.example']

const browser = await chromium.launch()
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
const revokeTokens = async () => {
  const l = await ok(await req.get('/api/me/agent-tokens'), 'tokens')
  for (const t of Array.isArray(l) ? l : (l.items ?? l.tokens ?? [])) if (t.name === TOKEN_NAME && !t.revoked_at) await req.delete(`/api/me/agent-tokens/${t.id}`, { headers: CSRF })
}

let rawToken = null
const mcp = await pwRequest.newContext({ baseURL: BASE, ignoreHTTPSErrors: true })
let rpcId = 0
const tool = async (name, args) => {
  const r = await mcp.post('/mcp', {
    headers: { Authorization: `Bearer ${rawToken}`, Accept: 'application/json, text/event-stream', 'Content-Type': 'application/json' },
    data: { jsonrpc: '2.0', id: ++rpcId, method: 'tools/call', params: { name, arguments: args } },
  })
  const body = await r.json()
  if (!r.ok() || body.error || body.result?.isError) throw new Error(`mcp ${name}: ${r.status()} ${JSON.stringify(body).slice(0, 300)}`)
  return body.result.structuredContent
}

try {
  await ok(await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } }), 'login')
  await removeCase()
  await revokeTokens()

  // (a) tokens de agente: se crea uno por el diálogo y se captura la vista del secreto (enmascarado)
  await page.goto('/account')
  const panel = page.getByRole('heading', { name: 'Acceso de agentes (MCP)' })
  await panel.scrollIntoViewIfNeeded()
  await page.getByRole('button', { name: 'Nuevo token' }).click()
  const dlg = page.getByRole('dialog', { name: 'Nuevo token de agente' })
  await dlg.getByLabel('Nombre').fill(TOKEN_NAME)
  await dlg.getByText('Lectura y escritura').click()
  await dlg.getByLabel('Contraseña actual').fill(PASSWORD)
  await dlg.getByRole('button', { name: 'Crear token' }).click()
  const shown = page.getByRole('dialog', { name: 'Token creado' })
  await shown.waitFor()
  // se guarda el secreto real solo en memoria y se sustituye en pantalla antes de capturar
  rawToken = await page.evaluate(() => {
    const m = /rst_pat_[A-Za-z0-9_-]{43}/
    let found = null
    for (const el of document.querySelectorAll('input, textarea')) if (m.test(el.value)) { found = el.value.match(m)[0]; el.value = 'rst_pat_…'; el.setAttribute('value', 'rst_pat_…') }
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    for (let n = w.nextNode(); n; n = w.nextNode()) if (m.test(n.nodeValue)) { found ??= n.nodeValue.match(m)[0]; n.nodeValue = n.nodeValue.replace(/rst_pat_[A-Za-z0-9_-]{43}/g, 'rst_pat_…') }
    return found
  })
  if (!rawToken) throw new Error('no se encontró el secreto en el diálogo')
  const leaked = await page.evaluate(() => /rst_pat_[A-Za-z0-9_-]{43}/.test(document.body.innerHTML + [...document.querySelectorAll('input,textarea')].map((e) => e.value).join('')))
  if (leaked) throw new Error('el secreto sigue visible')
  await shot('agentes-tokens.png')
  await shown.getByRole('button', { name: 'Ya lo he guardado' }).click()
  await shown.waitFor({ state: 'hidden' })

  // caso con un grafo de varios dominios
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const caso = await ok(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name: NAME, description: 'Caso de ejemplo para verificar las capturas de F7.',
        purpose: 'Comprobar las solicitudes de un agente con datos de documentación', legal_basis: 'internal_security',
        balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F7'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Huella' } }), 'grafo')).id
  const entities = DOMAINS.map((value, i) => ({ tmp_id: `d${i}`, type_id: 'rastro.Domain', value, x: i * 120, y: (i % 2) * 90 }))
  await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] } }), 'entidades')
  const state = await ok(await req.get(`/api/graphs/${gid}/state`), 'estado del grafo')
  const ids = DOMAINS.map((v) => state.entities.find((e) => e.value === v).id)

  // (b) el interruptor del caso, encendido por la interfaz
  await page.goto(`/cases/${caso.id}`)
  const sw = page.getByRole('switch', { name: 'Acceso del agente' })
  await sw.waitFor()
  await sw.scrollIntoViewIfNeeded()
  await sw.check({ force: true })
  await page.getByRole('switch', { name: 'Acceso del agente', checked: true }).waitFor()
  await page.waitForTimeout(800)
  await shot('agentes-acceso-caso.png')

  // (c) el agente propone una machine por MCP y se abre su diálogo de aprobación
  const out = await tool('run_machine', { graph_id: gid, machine_ref: 'core.domain_footprint', entity_ids: ids, reason: 'Mapear la superficie de empresa.example' })
  if (out.status !== 'pending_approval') throw new Error(`estado inesperado: ${out.status}`)
  await page.goto(`/agent-requests?id=${out.request_id}`)
  const ask = page.getByRole('dialog', { name: /Aprobar la machine/ })
  await ask.waitFor()
  await ask.getByText(DOMAINS[1]).first().waitFor()
  await shot('agentes-solicitud.png')

  // (d) la lista de solicitudes, con la pendiente
  await ask.getByRole('button', { name: 'Cerrar' }).first().click().catch(() => page.keyboard.press('Escape'))
  await ask.waitFor({ state: 'hidden' })
  await page.getByRole('heading', { name: 'Pendientes' }).waitFor()
  await shot('agentes-solicitudes.png')
  await req.post(`/api/agent-requests/${out.request_id}/reject`, { headers: CSRF, data: {} }).catch(() => {})
} finally {
  await removeCase().catch((e) => console.log('limpieza del caso:', String(e)))
  await revokeTokens().catch((e) => console.log('limpieza del token:', String(e)))
  await mcp.dispose()
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
