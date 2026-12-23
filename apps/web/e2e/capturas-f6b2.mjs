// Capturas de F6b-2 (docs/capturas/F6b-2/): el asistente de claves (claro y oscuro), el diálogo para añadir una clave
// (vacío: nunca se escribe una clave) y las condiciones que hay que aceptar para activar `exposure_cn`. Deja el
// paquete apagado, como venía.
//
// Requisitos: la pila en marcha y una cuenta de administración.
// Uso (desde apps/web):
//   RASTRO_E2E_USER=… RASTRO_E2E_PASSWORD=… node e2e/capturas-f6b2.mjs
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const USER = process.env.RASTRO_E2E_USER
const PASSWORD = process.env.RASTRO_E2E_PASSWORD
if (!USER || !PASSWORD) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../docs/capturas/F6b-2')
mkdirSync(OUT, { recursive: true })
const CSRF = { 'X-Rastro-CSRF': '1' }
const CN = 'exposure_cn'

const browser = await chromium.launch()
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2 })
await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
const req = ctx.request
const shot = async (name, locator) => {
  await page.waitForTimeout(700)
  await (locator ?? page).screenshot({ path: path.join(OUT, name) })
  console.log('captura', name)
}
const panel = () => page.getByRole('region', { name: 'Asistente de claves' })

try {
  const login = await req.post('/api/auth/login', { headers: CSRF, data: { username: USER, password: PASSWORD } })
  if (!login.ok()) throw new Error(`login: ${login.status()}`)
  await req.put(`/api/admin/packages/${CN}`, { headers: CSRF, data: { enabled: false } })

  // (a) el asistente de claves, en claro y en oscuro
  for (const theme of ['light', 'dark']) {
    await page.addInitScript((t) => localStorage.setItem('rastro_theme', t), theme)
    await page.goto('/admin/transforms')
    await panel().getByRole('button', { name: /(Añadir|Cambiar) clave abusech$/ }).waitFor()
    await panel().scrollIntoViewIfNeeded()
    await shot(`asistente-claves-${theme === 'light' ? 'claro' : 'oscuro'}.png`)
  }

  // (b) el diálogo de la clave, vacío
  await page.addInitScript(() => localStorage.setItem('rastro_theme', 'light'))
  await page.goto('/admin/transforms')
  await panel().getByRole('button', { name: /(Añadir|Cambiar) clave shodan$/ }).click()
  await page.getByRole('dialog').waitFor()
  await shot('clave-dialogo.png')
  await page.keyboard.press('Escape')

  // (c) las condiciones de exposure_cn, con el error de no marcar la casilla
  await page.getByRole('switch', { name: /Activar el paquete Exposición de servicios, jurisdicción china/ }).locator('xpath=..').click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Activar el paquete' }).click()
  await dialog.getByText('Marca la casilla para aceptar las condiciones.').waitFor()
  await shot('condiciones-exposure-cn.png')
  await page.keyboard.press('Escape')
} finally {
  await req.put(`/api/admin/packages/${CN}`, { headers: CSRF, data: { enabled: false } }).catch(() => {})
  await browser.close()
}
if (errors.length) console.log('errores de consola/página:\n' + errors.join('\n'))
