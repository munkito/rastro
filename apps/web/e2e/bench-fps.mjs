// Banco de fotogramas por segundo del grafo grande (F3b-B6, RNF-04).
//
// Con la pila en marcha, abre un grafo de BENCH_N entidades (50.000 por defecto) y 2 enlaces por entidad, espera a que
// el hilo quede libre y recorre la cámara durante 10 s: acercarse a un grupo, desplazarse a media distancia y alejarse
// hasta verlo todo. Mide el intervalo entre fotogramas (requestAnimationFrame) y la apertura.
// Falla (código 1) si el peor tramo baja de BENCH_MIN_FPS (30).
//
// Uso (desde apps/web):
//   RASTRO_E2E_BASE_URL=https://localhost RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/bench-fps.mjs
// Opcionales: BENCH_N (50000 o 100000), BENCH_MIN_FPS (30), BENCH_HEADED=1 (ventana visible), BENCH_PROFILE=1 (perfil
// de CPU del recorrido, lo que más tiempo propio gasta).
import { chromium } from 'playwright-core'
import { randomBytes } from 'node:crypto'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const N = Number(process.env.BENCH_N ?? 50_000)
const MIN_FPS = Number(process.env.BENCH_MIN_FPS ?? 30)
const CSRF = { 'X-Rastro-CSRF': '1' }
const CASE = 'Banco 50k'
const GRAPH = `Grafo fps ${N / 1000}k`
const CHUNK = 5000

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
  headless: process.env.BENCH_HEADED !== '1',
  args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'],
})
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 } })
await ctx.addInitScript(() => {
  localStorage.setItem('rastro.e2e', '1')
  window.__longtasks = []
  try {
    new PerformanceObserver((l) => {
      for (const e of l.getEntries()) window.__longtasks.push([e.startTime, e.duration])
    }).observe({ type: 'longtask', buffered: true })
  } catch {
    /* sin soporte */
  }
})
const req = ctx.request
const ok = async (r, what) => {
  if (!r.ok()) throw new Error(`${what}: ${r.status()} ${(await r.text()).slice(0, 300)}`)
  return r.json()
}

{
  const page = await ctx.newPage()
  await page.goto('/')
  await page.getByLabel('Usuario').fill(USER)
  await page.getByLabel('Contraseña').fill(PASSWORD)
  await page.getByRole('button', { name: 'Entrar' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'))
  await page.close()
}

async function bigGraph() {
  const list = await ok(await req.get('/api/cases', { params: { limit: '500' } }), 'listar casos')
  let c = list.find((x) => x.name === CASE)
  if (c) {
    const g = (await ok(await req.get(`/api/cases/${c.id}/graphs`), 'listar grafos')).find((x) => x.name === GRAPH)
    if (g) return { caseId: c.id, gid: g.id }
  } else {
    const next = new Date()
    next.setFullYear(next.getFullYear() + 1)
    c = await ok(
      await req.post('/api/cases', {
        headers: CSRF,
        data: {
          name: CASE,
          description: 'Banco de rendimiento',
          purpose: 'Medir el rendimiento del grafo grande',
          legal_basis: 'internal_security',
          balancing_text: null,
          review_date: null,
          retention_until: next.toISOString().slice(0, 10),
          tags: ['banco'],
        },
      }),
      'crear caso',
    )
  }
  const gid = (await ok(await req.post(`/api/cases/${c.id}/graphs`, { headers: CSRF, data: { name: GRAPH } }), 'crear grafo')).id
  const types = [
    ['rastro.Domain', (i) => `h${i}.grande.example`],
    ['rastro.IPv4Address', (i) => `10.${(i >> 16) & 255}.${(i >> 8) & 255}.${i & 255}`],
    ['rastro.EmailAddress', (i) => `u${i}@grande.example`],
  ]
  let version = 0
  const chunks = Math.ceil(N / CHUNK)
  // los grupos se reparten en una espiral: con 100.000 no se amontonan más que con 50.000
  for (let chunk = 0; chunk < chunks; chunk++) {
    const rr = 6000 * Math.sqrt((chunk + 1) / 10)
    const cx = Math.cos(chunk * 0.63 * 3.2) * rr
    const cy = Math.sin(chunk * 0.63 * 3.2) * rr
    const ents = []
    for (let k = 0; k < CHUNK; k++) {
      const i = chunk * CHUNK + k
      const [type_id, val] = types[i % 3]
      const r = 2600 * Math.sqrt(Math.random())
      const a = Math.random() * 2 * Math.PI
      ents.push({ tmp_id: `t${k}`, type_id, value: val(i), x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) })
    }
    const links = (pre) =>
      Array.from({ length: CHUNK }, (_, k) => {
        const s = Math.floor(Math.random() * CHUNK)
        let t = (s + 1 + Math.floor(Math.random() * 40)) % CHUNK
        if (t === s) t = (s + 1) % CHUNK
        return { tmp_id: `${pre}${k}`, source_id: `t${s}`, target_id: `t${t}` }
      })
    const ops = [
      { op_id: uuid7(), type: 'add_entities', payload: { entities: ents } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links('a') } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links('b') } },
    ]
    const r = await ok(
      await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: version, ops }, timeout: 180_000 }),
      'cargar',
    )
    version = r.version
  }
  return { caseId: c.id, gid }
}

const { caseId, gid } = await bigGraph()
const page = await ctx.newPage()
await page.goto(`/cases/${caseId}/graphs/${gid}`)
const label = `${(N / 1000).toFixed(0)}.000 entidades`
await page.getByText(new RegExp(label)).first().waitFor({ timeout: 180_000 })
const tCounter = await page.evaluate(() => performance.now())
const tIdle = await page.evaluate(async () => {
  for (;;) {
    const lt = window.__longtasks
    const last = lt.length ? lt[lt.length - 1][0] + lt[lt.length - 1][1] : 0
    if (performance.now() - last > 500) return last || performance.now()
    await new Promise((r) => setTimeout(r, 100))
  }
})

const cdp = process.env.BENCH_PROFILE === '1' ? await page.context().newCDPSession(page) : null
if (cdp) {
  await cdp.send('Profiler.enable')
  await cdp.send('Profiler.setSamplingInterval', { interval: 200 })
  await cdp.send('Profiler.start')
}
// recorrido fijo de 10 s (coordenadas de cámara de sigma: el grafo entero cabe en 0..1 con ratio 1)
const result = await page.evaluate(
  () =>
    new Promise((resolve) => {
      const p = window.__rastro
      const home = p.camera()
      const DUR = 10_000
      const lerp = (a, b, t) => a + (b - a) * t
      const at = (t) => {
        if (t < 0.3) {
          const k = t / 0.3
          return { x: lerp(home.x, 0.62, k), y: lerp(home.y, 0.55, k), ratio: home.ratio * Math.pow(0.03, k) }
        }
        if (t < 0.7) {
          const k = (t - 0.3) / 0.4
          return { x: lerp(0.62, 0.35, k), y: lerp(0.55, 0.42, k), ratio: home.ratio * lerp(0.03, 0.25, k) }
        }
        const k = (t - 0.7) / 0.3
        return { x: lerp(0.35, home.x, k), y: lerp(0.42, home.y, k), ratio: home.ratio * lerp(0.25, 1.2, k) }
      }
      const dts = { near: [], mid: [], far: [] }
      let t0 = 0
      let prev = 0
      const step = (now) => {
        if (!t0) t0 = prev = now
        const t = (now - t0) / DUR
        if (now !== prev) {
          const phase = t < 0.3 ? 'near' : t < 0.7 ? 'mid' : 'far'
          dts[phase].push(now - prev)
        }
        prev = now
        if (t >= 1) return resolve(dts)
        p.setCamera(at(t))
        requestAnimationFrame(step)
      }
      requestAnimationFrame(step)
    }),
)
if (cdp) {
  const { profile: p } = await cdp.send('Profiler.stop')
  const self = new Map()
  const byId = new Map(p.nodes.map((n) => [n.id, n]))
  for (let i = 0; i < p.samples.length; i++) {
    const f = byId.get(p.samples[i]).callFrame
    const key = `${f.functionName || '(anónima)'} ${f.url.split('/').pop()}:${f.lineNumber}`
    self.set(key, (self.get(key) ?? 0) + (p.timeDeltas[i] ?? 0))
  }
  console.log('perfil (tiempo propio):')
  for (const [k, us] of [...self].sort((a, b) => b[1] - a[1]).slice(0, 20)) console.log(`  ${(us / 1000).toFixed(0).padStart(6)} ms  ${k}`)
}
const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)]
const p95 = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length * 0.95)]
const all = [...result.near, ...result.mid, ...result.far]
const gpu = await page.evaluate(() => {
  const gl = document.createElement('canvas').getContext('webgl2')
  const ext = gl?.getExtension('WEBGL_debug_renderer_info')
  return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'desconocida'
})
console.log(`GPU: ${gpu}`)
// fotogramas entre tiempo: el navegador sin ventana no limita requestAnimationFrame a 60 Hz y la mediana engaña
const fps = (a) => (a.length ? (1000 * a.length) / a.reduce((s, x) => s + x, 0) : 0)
console.log(`apertura: contador ${(tCounter / 1000).toFixed(2)} s, hilo libre ${(tIdle / 1000).toFixed(2)} s`)
for (const k of ['near', 'mid', 'far'])
  console.log(`${k.padEnd(5)}: ${result[k].length} fotogramas, ${fps(result[k]).toFixed(1)} fps, p95 ${p95(result[k])?.toFixed(1)} ms`)
const total = fps(all)
// el peor tramo manda: alejarse con todo a la vista es lo que más cuesta
const worst = Math.min(...['near', 'mid', 'far'].map((k) => fps(result[k])))
console.log(
  `TOTAL ${N} entidades: ${all.length} fotogramas en 10 s, ${total.toFixed(1)} fps de media, peor tramo ${worst.toFixed(1)} fps (mínimo ${MIN_FPS})`,
)
await browser.close()
process.exit(worst >= MIN_FPS ? 0 : 1)
