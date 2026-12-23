// Capturas de F6b-3 (docs/capturas/F6b-3/): los conjuntos de datos con GeoLite2 (claro y oscuro), el asistente de
// claves con las fuentes de personas y organizaciones, y el diálogo de la clave de MaxMind (vacío: nunca se escribe
// una clave).
//
// Requisitos: la pila en marcha y una cuenta de administración.
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f6b3.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F6b-3')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }

const browser = await chromium.launch()
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const shot = async (name, locator) => {
  await page.waitForTimeout(700)
  await (locator ?? page).screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const panel = () => page.getByRole('region', { name: 'Asistente de claves' })

try {
  const login = await ctx.request.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } })
  if (!login.ok()) throw new Error(`login: ${login.status()}`)

  // (a) los conjuntos de datos, con GeoLite2, en claro y en oscuro
  for (const theme of ['light', 'dark']) {
    await page.addInitScript((t) => localStorage.setItem('rastro_theme', t), theme)
    await page.goto('/admin/datasets')
    const row = page.getByText(/GeoLite2/).first()
    await row.waitFor()
    await row.scrollIntoViewIfNeeded()
    await shot(`conjuntos-geolite2-${theme === 'light' ? 'claro' : 'oscuro'}.png`)
  }

  // (b) el asistente de claves, con las fuentes nuevas
  await page.addInitScript(() => localStorage.setItem('rastro_theme', 'light'))
  await page.goto('/admin/transforms')
  const hunter = panel().getByRole('button', { name: /(Añadir|Cambiar) clave hunter$/ })
  await hunter.waitFor()
  await hunter.scrollIntoViewIfNeeded()
  await shot('asistente-claves-personas.png')

  // (c) el diálogo de la clave de MaxMind, vacío
  await panel().getByRole('button', { name: /(Añadir|Cambiar) clave maxmind$/ }).click()
  await page.getByRole('dialog').waitFor()
  await shot('clave-maxmind-dialogo.png')
  await page.keyboard.press('Escape')
} finally {
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
