import { expect, test } from './fixtures'

/**
 * Machines (F5-E7): las pantallas de machines no desbordan a 375 px. Se lanza con `npm run e2e` contra la pila.
 * El editor se abre con su trozo de CodeMirror bajo demanda.
 */
test('móvil a 375 px: la lista y el editor de machines no desbordan', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  for (const path of ['/machines', '/machines/new']) {
    await page.goto(path)
    await expect(page.getByRole('main')).toBeVisible()
    await page.waitForTimeout(600)
    const [sw, iw] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth])
    expect(sw, `desborde en ${path}`).toBeLessThanOrEqual(iw)
  }
  await expect(page.locator('.cm-content')).toHaveAttribute('aria-label', 'Definición YAML de la machine')
})

/** F5 · E8: la administración de la automatización no desborda a 375 px (se comprobó también con `vite` y mocks). */
test('móvil a 375 px: Administración › Automatización no desborda', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  for (const path of ['/admin/automation', '/admin/automation?tab=webhooks']) {
    await page.goto(path)
    await expect(page.getByRole('main')).toBeVisible()
    await page.waitForTimeout(600)
    const [sw, iw] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth])
    expect(sw, `desborde en ${path}`).toBeLessThanOrEqual(iw)
  }
})
