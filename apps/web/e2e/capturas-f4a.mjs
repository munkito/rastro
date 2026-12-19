// Verificación de F4a con capturas (docs/capturas/F4a/): menú «Archivo», asistente de importación (claro, oscuro y
// 375 px), resumen, grafo importado y diálogo de exportar. Crea el caso «Verificación F4a» (datos de documentación:
// *.example y 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) y lo borra al terminar. No sale a Internet.
//
// Uso (desde apps/web, con la pila en marcha):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f4a.mjs
import { chromium } from 'playwright-core'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F4a')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const NAME = 'Verificación F4a'

const HOSTS = ['www', 'mail', 'vpn', 'api', 'portal', 'cdn', 'intranet', 'tienda']
const REGS = ['Registro Ejemplo S.L.', 'Dominios Demo', 'Registro Ejemplo S.L.']
const IPS = ['192.0.2.', '198.51.100.', '203.0.113.']
const rows = (domain, extra = []) => [
  ...HOSTS.map((h, i) => `${h}.${domain};${IPS[i % 3]}${10 + i};${REGS[i % 3]}`),
  ...extra,
]
const csv = (domain, extra) => ['dominio;direccion_ip;registrador', ...rows(domain, extra)].join('\n')
const dir = mkdtempSync(path.join(tmpdir(), 'rastro-f4a-cap-'))
const f1 = path.join(dir, 'infraestructura-ejemplo.csv')
writeFileSync(f1, csv('acme.example', ['intranet2.acme.example;999.999.1.1;Dominios Demo']))
const f2 = path.join(dir, 'segundo-lote.csv')
writeFileSync(f2, csv('globex.example'))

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
  await page.waitForTimeout(700)
  await page.screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const removeCase = async () => {
  for (const c of await ok(await req.get('/api/cases', { params: { limit: '500' } }), 'casos'))
    if (c.name === NAME) await req.delete(`/api/cases/${c.id}`, { headers: CSRF, params: { confirm: c.name } })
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
        name: NAME, description: 'Caso de ejemplo para verificar importar y exportar de F4a.',
        purpose: 'Comprobar el asistente de importación y la exportación con datos de documentación', legal_basis: 'internal_security',
        balancing_text: null, review_date: null, retention_until: next.toISOString().slice(0, 10), tags: ['verificación', 'F4a'],
      },
    }),
    'crear caso',
  )
  const gid = (await ok(await req.post(`/api/cases/${caso.id}/graphs`, { headers: CSRF, data: { name: 'Infraestructura de ejemplo' } }), 'grafo')).id
  // Algo previo en el grafo, para que la importación se fusione con lo que ya hay.
  await ok(
    await req.post(`/api/graphs/${gid}/ops`, {
      headers: CSRF,
      data: {
        base_version: 0,
        ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities: [
          { tmp_id: 'a', type_id: 'rastro.Domain', value: 'acme.example', x: 0, y: 0 },
          { tmp_id: 'b', type_id: 'rastro.Organization', value: 'Acme Ejemplo S.A.', x: -250, y: 0 },
        ] } }],
      },
    }),
    'entidades previas',
  )

  const open = async (url) => {
    await page.goto(url)
    await page.getByRole('toolbar').waitFor()
    await page.locator('[data-graph-canvas] canvas').first().waitFor()
  }
  const dlg = () => page.getByRole('dialog', { name: 'Importar datos' })
  const mapColumns = async () => {
    await page.getByText(/^Cómo leer «/).waitFor()
    await dlg().getByLabel('Qué es la columna dominio').selectOption('entity')
    await dlg().getByLabel('Tipo de entidad de la columna dominio').selectOption('rastro.Domain')
    await dlg().getByLabel('Qué es la columna direccion_ip').selectOption('entity')
    await dlg().getByLabel('Tipo de entidad de la columna direccion_ip').selectOption('rastro.IPv4Address')
    await dlg().getByLabel('Qué es la columna registrador').selectOption('property')
    await dlg().getByLabel('Propiedad de la columna (registrador)').selectOption({ label: 'dominio' })
    await dlg().getByLabel('Nombre de la propiedad (registrador)').fill('registrador')
    await dlg().getByRole('button', { name: 'Añadir enlace' }).click()
    await dlg().getByLabel('Columna de origen (Enlace 1)').selectOption({ label: 'dominio' })
    await dlg().getByLabel('Columna de destino (Enlace 1)').selectOption({ label: 'direccion_ip' })
    await dlg().getByLabel('Etiqueta del enlace (Enlace 1)').fill('resuelve a')
  }
  const startImport = async (file) => {
    await page.getByRole('button', { name: 'Archivo', exact: true }).click()
    await page.getByRole('menuitem', { name: 'Importar…' }).click()
    await dlg().getByLabel('Fichero que importar').setInputFiles(file)
    await mapColumns()
  }

  await open(`/cases/${caso.id}/graphs/${gid}`)

  // 01 menú Archivo
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menu', { name: 'Archivo' }).waitFor()
  await shot('01-menu-archivo.png')
  await page.keyboard.press('Escape')

  // 02 asistente con columnas asignadas
  await startImport(f1)
  await dlg().getByRole('heading', { name: 'Columnas' }).scrollIntoViewIfNeeded()
  await shot('02-asistente-mapeo.png')

  // 03 resumen
  await dlg().getByRole('button', { name: 'Importar', exact: true }).click()
  await page.getByText('Importación terminada').waitFor({ timeout: 60_000 })
  await dlg().getByText('Primeros elementos saltados').scrollIntoViewIfNeeded()
  await shot('03-resumen-importacion.png')

  // 04 grafo con lo importado
  await dlg().getByRole('button', { name: 'Cerrar', exact: true }).click()
  await dlg().waitFor({ state: 'hidden' })
  await page.getByRole('button', { name: 'Ver todo' }).click()
  await page.waitForTimeout(1200)
  await shot('04-grafo-importado.png')

  // 05 exportar .rastro con el aviso de evidencias
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Exportar como .rastro…' }).click()
  await page.getByRole('dialog', { name: 'Exportar como .rastro' }).getByText(/datos personales/).waitFor()
  await page.getByRole('dialog', { name: 'Exportar como .rastro' }).getByRole('checkbox').check()
  await shot('05-exportar-rastro.png')
  await page.keyboard.press('Escape')
  await page.getByRole('dialog', { name: 'Exportar como .rastro' }).waitFor({ state: 'hidden' })

  // 06 asistente en tema oscuro
  await page.getByRole('button', { name: 'Cambiar a tema oscuro' }).click()
  await startImport(f2)
  await dlg().getByRole('heading', { name: 'Columnas' }).scrollIntoViewIfNeeded()
  await shot('06-asistente-oscuro.png')
  await dlg().getByRole('button', { name: 'Cancelar', exact: true }).click()
  await dlg().waitFor({ state: 'hidden' })
  await page.getByRole('button', { name: 'Cambiar a tema claro' }).click()

  // 07 asistente a 375 px
  await page.setViewportSize({ width: 375, height: 812 })
  await open(`/cases/${caso.id}/graphs/${gid}`)
  await page.getByRole('toolbar').getByRole('button', { name: 'Más acciones' }).click()
  await page.getByRole('button', { name: 'Archivo', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Importar…' }).click()
  await dlg().getByLabel('Fichero que importar').setInputFiles(f2)
  await mapColumns()
  await dlg().getByRole('heading', { name: 'Columnas' }).scrollIntoViewIfNeeded()
  await shot('07-asistente-375.png')
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  console.log(wide ? 'AVISO: hay desplazamiento horizontal a 375 px' : 'sin desplazamiento horizontal a 375 px')
} finally {
  await removeCase()
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
