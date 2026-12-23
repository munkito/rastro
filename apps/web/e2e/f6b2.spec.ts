import { expect, test } from './fixtures'

/**
 * Cierre de F6b-2 (docs/F6b-2-PLAN.md, E8): el asistente de claves lista las fuentes con clave y el enlace para
 * conseguirla, y activar un paquete apagado por defecto con aviso (`exposure_cn`) pide aceptar sus condiciones.
 * No se comprueba ninguna clave real: la comprobación sale a la fuente de verdad y el E2E no tiene claves (las
 * pruebas de la API la cubren con respuestas grabadas). Hace falta una cuenta de administración.
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const CN = 'exposure_cn'

test.describe('F6b-2: fuentes con clave', () => {
  test.afterEach(async ({ api }) => {
    // deja el paquete como venía (apagado), pase lo que pase en la prueba
    await api.req.put(`/api/admin/packages/${CN}`, { headers: CSRF, data: { enabled: false } })
  })

  test('el asistente lista las fuentes con su enlace y el estado de la clave', async ({ page, api }) => {
    void api
    await page.goto('/admin/transforms')
    const panel = page.getByRole('region', { name: 'Asistente de claves' })
    await expect(panel).toBeVisible()
    for (const source of ['abusech', 'shodan', 'fofa', 'builtwith']) {
      await expect(panel.getByRole('button', { name: new RegExp(`(Añadir|Cambiar) clave ${source}$`) })).toBeVisible()
    }
    const link = panel.getByRole('link', { name: /Conseguir la clave abusech/ })
    await expect(link).toHaveAttribute('href', /^https:\/\//)
    await expect(link).toHaveAttribute('rel', /noopener/)
    // añadir una clave abre el diálogo con el campo oculto; se cierra sin guardar nada
    await panel.getByRole('button', { name: /(Añadir|Cambiar) clave abusech$/ }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByLabel(/Clave/)).toHaveAttribute('type', 'password')
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
  })

  test('activar exposure_cn pide aceptar las condiciones, que nombran China', async ({ page, api }) => {
    await page.goto('/admin/transforms')
    const toggle = page.getByRole('switch', { name: /Activar el paquete Exposición de servicios, jurisdicción china/ })
    await expect(toggle).not.toBeChecked()
    await toggle.locator('xpath=..').click() // el input es sr-only: se pulsa su etiqueta, como una persona
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByText(/China/).first()).toBeVisible()
    // sin marcar la casilla no se activa
    await dialog.getByRole('button', { name: 'Activar el paquete' }).click()
    await expect(dialog.getByText('Marca la casilla para aceptar las condiciones.')).toBeVisible()
    await dialog.getByRole('checkbox', { name: 'He leído las condiciones y las acepto' }).check()
    await dialog.getByRole('button', { name: 'Activar el paquete' }).click()
    await expect(dialog).toBeHidden()
    await expect(toggle).toBeChecked()
    const audit = await api.req.get('/api/audit?action=package.terms_accepted')
    if (audit.ok()) expect(JSON.stringify(await audit.json())).toContain(CN)
  })
})
