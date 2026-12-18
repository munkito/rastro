// Verificación manual de F1 con capturas (docs/capturas/F1/).
//
// Recorre la prueba manual de 5 pasos del cierre de F1 sobre la app en marcha y guarda una captura
// por paso. Crea (o recrea) el caso «Verificación F1» y, para la captura del grafo grande, el caso
// «Verificación F1 (50k)» con 50.000 entidades y 100.000 enlaces.
//
// Uso (desde apps/web, con la pila en marcha):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f1.mjs
// Las credenciales solo se leen del entorno; ninguna captura muestra la contraseña.
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F1')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const BIG = process.env.RASTRO_CAPTURAS_BIG !== '0'

function uuid7() {
  const b = randomBytes(16)
  const ms = BigInt(Date.now())
  for (let i = 0; i < 6; i++) b[i] = Number((ms >> BigInt(8 * (5 - i))) & 0xffn)
  b[6] = (b[6] & 0x0f) | 0x70
  b[8] = (b[8] & 0x3f) | 0x80
  const h = b.toString('hex')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

const browser = await chromium.launch({
  args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'],
})
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const req = ctx.request
const shot = async (name) => {
  await page.waitForTimeout(400)
  await page.screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const expectOk = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.json()
}

async function freshCase(name) {
  const list = await expectOk(await req.get('/api/cases', { params: { limit: '500' } }), 'listar casos')
  for (const c of list)
    if (c.name === name) {
      const t = Date.now()
      await req.delete(`/api/cases/${c.id}`, { headers: CSRF, params: { confirm: c.name }, timeout: 600_000 })
      console.log(`caso «${name}» anterior borrado en ${((Date.now() - t) / 1000).toFixed(1)} s`)
    }
  const next = new Date()
  next.setFullYear(next.getFullYear() + 1)
  const c = await expectOk(
    await req.post('/api/cases', {
      headers: CSRF,
      data: {
        name,
        description: 'Caso de ejemplo creado al verificar la fase F1.',
        purpose: 'Comprobar el editor de grafos de F1 con datos de ejemplo',
        legal_basis: 'internal_security',
        balancing_text: null,
        review_date: null,
        retention_until: next.toISOString().slice(0, 10),
        tags: ['verificación', 'F1'],
      },
    }),
    'crear caso',
  )
  return c.id
}
const newGraph = async (caseId, name) =>
  (await expectOk(await req.post(`/api/cases/${caseId}/graphs`, { headers: CSRF, data: { name } }), 'crear grafo')).id
const state = (gid) => req.get(`/api/graphs/${gid}/state`).then((r) => r.json())
const canvas = () => page.locator('[data-graph-canvas]')
const points = () => page.evaluate(() => window.__rastro.allScreen())
async function at(value) {
  const b = await canvas().boundingBox()
  const p = (await points())[value]
  if (!p) throw new Error(`no está el nodo ${value}`)
  return { x: b.x + p.x, y: b.y + p.y }
}
async function settle(gid, check, what) {
  for (let i = 0; i < 60; i++) {
    const s = await state(gid)
    if (check(s)) return s
    await page.waitForTimeout(250)
  }
  throw new Error(`no se cumplió: ${what}`)
}

// 1. Login (la captura se toma antes de escribir la contraseña)
await page.goto('/')
await page.getByLabel('Usuario').fill(USER)
await shot('01-login.png')
await page.getByLabel('Contraseña').fill(PASSWORD)
await page.getByRole('button', { name: 'Entrar' }).click()
await page.waitForURL((u) => !u.pathname.startsWith('/login'))

// 2. Caso y su grafo
const caseId = await freshCase('Verificación F1')
const gid = await newGraph(caseId, 'Grafo de la verificación')
await page.goto(`/cases/${caseId}`)
await page.getByRole('link', { name: /Grafo de la verificación/ }).first().waitFor()
await shot('02-caso-con-grafo.png')
await page.getByRole('link', { name: /Grafo de la verificación/ }).first().click()
await page.getByRole('toolbar').first().waitFor()
await page.locator('[data-graph-canvas] canvas').first().waitFor()
await shot('03-grafo-vacio.png')

// 3. Arrastrar «Dominio» desde la paleta y editar su valor
const palette = page.getByRole('complementary', { name: 'Paleta de entidades' })
const b = await canvas().boundingBox()
await palette.getByText('Dominio', { exact: true }).first().dragTo(canvas(), { targetPosition: { x: b.width / 2, y: b.height / 2 } })
const s1 = await settle(gid, (s) => s.entities.length === 1, 'una entidad tras arrastrar')
const first = await at(s1.entities[0].value)
await page.mouse.dblclick(first.x, first.y)
const editor = page.getByRole('textbox').filter({ hasText: '' }).last()
await editor.waitFor()
await page.keyboard.press('Control+A')
await page.keyboard.type('ejemplo.com')
await page.keyboard.press('Enter')
await settle(gid, (s) => s.entities[0]?.value === 'ejemplo.com', 'valor ejemplo.com')
await shot('04-dominio-creado.png')

// 4. Pegar entidades mezcladas, con ejemplo.com repetido en mayúsculas y con punto final
const pasted = ['EJEMPLO.COM.', 'rastro.example', 'correo.example.org', '198.51.100.7', '203.0.113.42', 'ana@ejemplo.com', 'soporte@correo.example.org', '2001:db8::1']
await page.getByRole('button', { name: 'Pegar entidades' }).click()
const dlg = page.getByRole('dialog', { name: 'Pegar entidades' })
await dlg.getByRole('textbox', { name: 'Texto con las entidades' }).fill(pasted.join('\n'))
const go = dlg.getByRole('button', { name: /^Crear \d/ })
await go.waitFor()
await shot('05-pegar-vista-previa.png')
await go.click()
const s2 = await settle(gid, (s) => s.entities.length === pasted.length, `${pasted.length} entidades (ejemplo.com sin duplicar)`)
const dupes = s2.entities.filter((e) => e.value_norm === 'ejemplo.com').length
if (dupes !== 1) throw new Error(`ejemplo.com aparece ${dupes} veces`)
await page.getByRole('button', { name: 'Ver todo' }).click()
// el aviso del pegado se cierra para que no tape nodos
await page.getByRole('button', { name: 'Cerrar aviso' }).click()
await page.waitForTimeout(600)
await shot('06-pegado-sin-duplicados.png')

// 5. Enlace con Mayús + arrastrar, mover, deshacer y rehacer
await page.waitForTimeout(400)
const [pa, pb] = [await at('ejemplo.com'), await at('ana@ejemplo.com')]
await page.keyboard.down('Shift')
await page.mouse.move(pa.x, pa.y)
await page.mouse.down()
await page.mouse.move(pb.x, pb.y, { steps: 15 })
await page.mouse.up()
await page.keyboard.up('Shift')
await settle(gid, (s) => s.links.length === 1, 'un enlace')
await page.waitForTimeout(300)
await page.mouse.click(pb.x, pb.y)
await shot('07-enlace-creado.png')
const before = (await state(gid)).entities.find((e) => e.value === '198.51.100.7')
const pm = await at('198.51.100.7')
await page.waitForTimeout(300)
await page.mouse.move(pm.x, pm.y)
await page.mouse.down()
await page.mouse.move(pm.x + 160, pm.y + 90, { steps: 15 })
await page.mouse.up()
await settle(gid, (s) => s.entities.find((e) => e.id === before.id).x !== before.x, 'nodo movido')
await shot('08-nodo-movido.png')
await canvas().focus()
await page.keyboard.press('Control+z')
await settle(gid, (s) => s.entities.find((e) => e.id === before.id).x === before.x, 'movimiento deshecho')
await shot('09-deshacer.png')
await page.keyboard.press('Control+y')
await settle(gid, (s) => s.entities.find((e) => e.id === before.id).x !== before.x, 'movimiento rehecho')

// 6. Recargar: todo sigue ahí; lista y ayuda de atajos
await page.reload()
await page.locator('[data-graph-canvas] canvas').first().waitFor()
await page.waitForTimeout(800)
await shot('10-tras-recargar.png')
await canvas().focus()
await page.keyboard.press('l')
await page.getByRole('grid').first().waitFor().catch(() => {})
await shot('11-lista.png')
await page.keyboard.press('Escape')
await page.keyboard.press('?')
await page.getByRole('dialog').first().waitFor()
await shot('12-atajos.png')
await page.keyboard.press('Escape')

// 7. Grafo grande: 50.000 entidades y 100.000 enlaces
if (BIG) {
  const bigCase = await freshCase('Verificación F1 (50k)')
  const bg = await newGraph(bigCase, 'Grafo de 50.000 nodos')
  let version = 0
  const types = [
    ['rastro.Domain', (i) => `h${i}.grande.example`],
    ['rastro.IPv4Address', (i) => `10.${(i >> 16) & 255}.${(i >> 8) & 255}.${i & 255}`],
    ['rastro.EmailAddress', (i) => `u${i}@grande.example`],
  ]
  const t0 = Date.now()
  for (let chunk = 0; chunk < 10; chunk++) {
    const cx = Math.cos(chunk * 0.63) * 6000
    const cy = Math.sin(chunk * 0.63) * 6000
    const ents = []
    for (let k = 0; k < 5000; k++) {
      const i = chunk * 5000 + k
      const [type_id, val] = types[i % 3]
      const r = 2600 * Math.sqrt(Math.random())
      const a = Math.random() * 2 * Math.PI
      ents.push({ tmp_id: `t${k}`, type_id, value: val(i), x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) })
    }
    const links = (n) =>
      Array.from({ length: n }, (_, k) => {
        const s = Math.floor(Math.random() * 5000)
        let t = (s + 1 + Math.floor(Math.random() * 40)) % 5000
        if (t === s) t = (s + 1) % 5000
        return { tmp_id: `l${k}-${Math.random().toString(36).slice(2, 8)}`, source_id: `t${s}`, target_id: `t${t}` }
      })
    const ops = [
      { op_id: uuid7(), type: 'add_entities', payload: { entities: ents } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links(5000) } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links(5000) } },
    ]
    const r = await expectOk(await req.post(`/api/graphs/${bg}/ops`, { headers: CSRF, data: { base_version: version, ops }, timeout: 120_000 }), 'cargar grafo grande')
    version = r.version
  }
  const big = await state(bg)
  console.log(`grafo grande: ${big.entities.length} entidades, ${big.links.length} enlaces, carga por API ${((Date.now() - t0) / 1000).toFixed(1)} s`)
  const tOpen = Date.now()
  await page.goto(`/cases/${bigCase}/graphs/${bg}`)
  // abierto = el contador de la barra muestra las 50.000 entidades (estado descargado y grafo montado)
  await page.getByText(/50\.000 entidades/).first().waitFor({ timeout: 120_000 })
  const tReady = Date.now()
  const stateTiming = await page.evaluate(() => {
    const r = performance.getEntriesByType('resource').find((e) => /\/state(\?|$)/.test(e.name))
    return r ? { total: r.duration, wait: r.responseStart - r.requestStart, download: r.responseEnd - r.responseStart, bytes: r.encodedBodySize } : null
  })
  console.log(`grafo grande abierto en ${((tReady - tOpen) / 1000).toFixed(2)} s (navegación + GET /state + montar el grafo)`)
  if (stateTiming)
    console.log(`  GET /state en el navegador: ${(stateTiming.total / 1000).toFixed(2)} s (servidor ${(stateTiming.wait / 1000).toFixed(2)} s, descarga ${(stateTiming.download / 1000).toFixed(2)} s, ${(stateTiming.bytes / 1048576).toFixed(1)} MiB comprimidos)`)
  await page.getByRole('button', { name: 'Ver todo' }).click()
  await page.waitForTimeout(1500)
  await shot('13-grafo-50k.png')
  // zoom sobre una zona con nodos (el centro del anillo está vacío)
  const c = await canvas().boundingBox()
  const target = await page.evaluate(({ w, h }) => {
    const pts = Object.values(window.__rastro.allScreen())
    const inside = pts.filter((p) => p.x > w * 0.2 && p.x < w * 0.8 && p.y > h * 0.15 && p.y < h * 0.85)
    // el nodo más cercano a la horizontal central, empezando por la izquierda: cae en el anillo
    return inside.sort((a, b) => Math.abs(a.y - h / 2) - Math.abs(b.y - h / 2) || a.x - b.x)[0]
  }, { w: c.width, h: c.height })
  await page.mouse.move(c.x + target.x, c.y + target.y)
  for (let i = 0; i < 14; i++) {
    await page.mouse.wheel(0, -240)
    await page.waitForTimeout(60)
  }
  await page.waitForTimeout(1200)
  // con el zoom cercano tiene que haber etiquetas (en F1 faltaban fuera del lienzo de zoom 1)
  const shown = await page.evaluate(() => window.__rastro.labels().length)
  console.log(`etiquetas visibles con zoom cercano: ${shown}`)
  if (shown < 5) throw new Error(`con zoom cercano solo hay ${shown} etiquetas`)
  await shot('14-grafo-50k-zoom.png')
}

console.log(errors.length ? `errores de consola:\n${errors.join('\n')}` : 'sin errores de consola')
await browser.close()
