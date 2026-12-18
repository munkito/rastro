// Banco de pruebas de apertura del grafo de 50.000 entidades y 100.000 enlaces.
//
// Mide, con la pila en marcha:
//   1. Abrir el grafo en el navegador (varias veces): GET /state (servidor, descarga, bytes), el
//      contador «50.000 entidades» visible, el primer fotograma de sigma con el grafo y el hilo
//      principal libre (500 ms sin tareas largas).
//   2. Mover las 50.000 entidades con una operación `move`: bytes de la respuesta y, con BENCH_PSQL,
//      de la fila del registro (`graph_ops`).
//
// Uso (desde apps/web):
//   RASTRO_E2E_BASE_URL=https://localhost RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/bench-50k.mjs
// Opcionales: BENCH_RUNS (3), BENCH_PROFILE=1 (perfil de CPU de la primera apertura en
// <tmpdir>/bench-50k.cpuprofile), BENCH_MOVE=0 (sin la parte 2). El caso «Banco 50k» se reutiliza si existe.
import { chromium } from 'playwright-core'
import { randomBytes } from 'node:crypto'
import { writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const RUNS = Number(process.env.BENCH_RUNS ?? 3)
const CSRF = { 'X-Rastro-CSRF': '1' }
const CASE = 'Banco 50k'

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
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 } })
await ctx.addInitScript(() => {
  localStorage.setItem('rastro.e2e', '1')
  // tareas largas del hilo principal, para saber cuándo queda libre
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

// sesión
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
    for (const g of await ok(await req.get(`/api/cases/${c.id}/graphs`), 'listar grafos')) {
      const st = await ok(await req.get(`/api/graphs/${g.id}/state`, { timeout: 60_000 }), 'estado')
      if (st.entities.length === 50_000) return { caseId: c.id, gid: g.id }
    }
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
  const gid = (await ok(await req.post(`/api/cases/${c.id}/graphs`, { headers: CSRF, data: { name: 'Grafo 50k' } }), 'crear grafo')).id
  const types = [
    ['rastro.Domain', (i) => `h${i}.grande.example`],
    ['rastro.IPv4Address', (i) => `10.${(i >> 16) & 255}.${(i >> 8) & 255}.${i & 255}`],
    ['rastro.EmailAddress', (i) => `u${i}@grande.example`],
  ]
  let version = 0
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
    const links = (pre) =>
      Array.from({ length: 5000 }, (_, k) => {
        const s = Math.floor(Math.random() * 5000)
        let t = (s + 1 + Math.floor(Math.random() * 40)) % 5000
        if (t === s) t = (s + 1) % 5000
        return { tmp_id: `${pre}${k}`, source_id: `t${s}`, target_id: `t${t}` }
      })
    const ops = [
      { op_id: uuid7(), type: 'add_entities', payload: { entities: ents } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links('a') } },
      { op_id: uuid7(), type: 'add_links', payload: { links: links('b') } },
    ]
    const r = await ok(await req.post(`/api/graphs/${gid}/ops`, { headers: CSRF, data: { base_version: version, ops }, timeout: 120_000 }), 'cargar')
    version = r.version
  }
  console.log(`grafo creado en ${((Date.now() - t0) / 1000).toFixed(1)} s`)
  return { caseId: c.id, gid }
}

const { caseId, gid } = await bigGraph()
const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)]
const s = (ms) => `${(ms / 1000).toFixed(2)} s`

// ---- 1. apertura -------------------------------------------------------------------------
const rows = []
for (let run = 0; run < RUNS; run++) {
  const page = await ctx.newPage()
  const profile = run === 0 && process.env.BENCH_PROFILE === '1'
  const cdp = profile ? await page.context().newCDPSession(page) : null
  if (cdp) {
    await cdp.send('Profiler.enable')
    await cdp.send('Profiler.setSamplingInterval', { interval: 200 })
    await cdp.send('Profiler.start')
  }
  // t0 = inicio de la navegación (performance.now() cuenta desde ahí)
  const t0 = 0
  await page.goto(`/cases/${caseId}/graphs/${gid}`)
  await page.getByText(/50\.000 entidades/).first().waitFor({ timeout: 120_000 })
  const tCounter = await page.evaluate(() => performance.now())
  // primer fotograma con el grafo: el lienzo de sigma pinta en el siguiente rAF
  const tFrame = await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(performance.now())))))
  // hilo libre: 500 ms seguidos sin tareas largas
  const tIdle = await page.evaluate(async () => {
    for (;;) {
      const lt = window.__longtasks
      const last = lt.length ? lt[lt.length - 1][0] + lt[lt.length - 1][1] : 0
      if (performance.now() - last > 500) return last || performance.now()
      await new Promise((r) => setTimeout(r, 100))
    }
  })
  const st = await page.evaluate(() => {
    const r = performance.getEntriesByType('resource').find((e) => /\/state(\?|$)/.test(e.name))
    const marks = Object.fromEntries(performance.getEntriesByType('mark').filter((m) => m.name.startsWith('rastro:')).map((m) => [m.name, m.startTime]))
    return r ? { start: r.startTime, wait: r.responseStart - r.requestStart, download: r.responseEnd - r.responseStart, end: r.responseEnd, bytes: r.encodedBodySize, raw: r.decodedBodySize, marks } : null
  })
  const heap = await page.evaluate(() => performance.memory?.usedJSHeapSize ?? 0)
  if (cdp) {
    const { profile: p } = await cdp.send('Profiler.stop')
    writeFileSync(path.join(tmpdir(), 'bench-50k.cpuprofile'), JSON.stringify(p))
    // marcas en el reloj del perfil: la de `effect` separa el montaje de lo que viene después
    const origin = await page.evaluate(() => performance.timeOrigin)
    writeFileSync(path.join(tmpdir(), 'bench-50k.marks.json'), JSON.stringify({ origin, marks: st?.marks ?? {} }))
    summarizeProfile(p)
  }
  const row = {
    counter: tCounter - t0,
    frame: tFrame - t0,
    idle: tIdle - t0,
    stateStart: st?.start ?? NaN,
    stateServer: st?.wait ?? NaN,
    stateDownload: st?.download ?? NaN,
    stateEnd: st ? st.end - t0 : NaN,
    afterState: st ? tFrame - st.end : NaN,
    bytes: st?.bytes ?? 0,
    raw: st?.raw ?? 0,
    heap,
  }
  rows.push(row)
  const marks = st?.marks ?? {}
  console.log(
    `apertura ${run + 1}: contador ${s(row.counter)}, primer fotograma ${s(row.frame)}, hilo libre ${s(row.idle)} | ` +
      `/state desde ${s(row.stateStart)}, servidor ${s(row.stateServer)}, descarga ${s(row.stateDownload)}, ${(row.bytes / 1048576).toFixed(1)} MiB (${(row.raw / 1048576).toFixed(1)} MiB sin comprimir) | ` +
      `después de /state ${s(row.afterState)} | heap ${(heap / 1048576).toFixed(0)} MiB` +
      (Object.keys(marks).length ? ` | marcas ${Object.entries(marks).map(([k, v]) => `${k.slice(7)}=${s(v - t0)}`).join(' ')}` : ''),
  )
  await page.close()
}
const pick = (k) => med(rows.map((r) => r[k]))
console.log(
  `MEDIANA (${RUNS}): contador ${s(pick('counter'))}, primer fotograma ${s(pick('frame'))}, hilo libre ${s(pick('idle'))}, ` +
    `/state servidor ${s(pick('stateServer'))} + descarga ${s(pick('stateDownload'))}, después de /state ${s(pick('afterState'))}`,
)

function summarizeProfile(p) {
  const self = new Map()
  const byId = new Map(p.nodes.map((n) => [n.id, n]))
  const dt = new Map()
  for (let i = 0; i < p.samples.length; i++) dt.set(p.samples[i], (dt.get(p.samples[i]) ?? 0) + (p.timeDeltas[i] ?? 0))
  for (const [id, us] of dt) {
    const n = byId.get(id)
    const f = n.callFrame
    const key = `${f.functionName || '(anónima)'} ${f.url.split('/').pop()}:${f.lineNumber}`
    self.set(key, (self.get(key) ?? 0) + us)
  }
  const top = [...self].sort((a, b) => b[1] - a[1]).slice(0, 25)
  console.log('perfil (tiempo propio):')
  for (const [k, us] of top) console.log(`  ${(us / 1000).toFixed(0).padStart(6)} ms  ${k}`)
}

// ---- 2. mover las 50.000 -----------------------------------------------------------------
if (process.env.BENCH_MOVE !== '0') {
  const state = await ok(await req.get(`/api/graphs/${gid}/state`, { timeout: 60_000 }), 'estado')
  const positions = state.entities.map((e) => ({ id: e.id, x: e.x + 10, y: e.y }))
  const t = Date.now()
  const r = await req.post(`/api/graphs/${gid}/ops`, {
    headers: CSRF,
    data: { base_version: state.version, ops: [{ op_id: uuid7(), type: 'move', payload: { positions } }] },
    timeout: 120_000,
  })
  const body = await r.body()
  if (!r.ok()) throw new Error(`mover: ${r.status()} ${body.toString().slice(0, 300)}`)
  const res = JSON.parse(body.toString())
  console.log(
    `mover ${positions.length}: ${((Date.now() - t) / 1000).toFixed(2)} s, respuesta ${(body.length / 1048576).toFixed(1)} MiB, ` +
      `${res.results[0].effects.length} efectos`,
  )
  // tamaño de la fila en el registro (graph_ops), si hay acceso a la base de datos
  const sql = `SELECT pg_column_size(payload), pg_column_size(effects), octet_length(effects::text) FROM graph_ops WHERE graph_id = '${gid}' ORDER BY seq DESC LIMIT 1`
  const psql = process.env.BENCH_PSQL // p. ej. «docker exec -i rastro-perf-postgres-1 psql -U rastro -d rastro -tA»
  if (psql) {
    const { execSync } = await import('node:child_process')
    const [payload, effects, text] = execSync(psql, { input: sql }).toString().trim().split('|').map(Number)
    console.log(`registro: payload ${(payload / 1048576).toFixed(1)} MiB y effects ${(effects / 1048576).toFixed(1)} MiB en disco (effects en texto ${(text / 1048576).toFixed(1)} MiB)`)
  }
}

await browser.close()
