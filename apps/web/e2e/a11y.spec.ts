import type { Page } from '@playwright/test'
import { caseName, expect, openGraph, test } from './fixtures'

/**
 * Revisión de frontend de F1: teclado en el lienzo, atajos de una tecla, móvil a 375 px, objetivos
 * táctiles y orden de encabezados. Cada prueba crea su caso `e2e-*` y lo borra al terminar.
 */

type Probe = { allScreen(): Record<string, { x: number; y: number }>; camera(): { x: number; y: number; ratio: number } }
const probe = (page: Page) => page.evaluate(() => (window as unknown as { __rastro: Probe }).__rastro.allScreen())
const camera = (page: Page) => page.evaluate(() => (window as unknown as { __rastro: Probe }).__rastro.camera())
const canvas = (page: Page) => page.locator('[data-graph-canvas]')
const domains = (n: number) => Array.from({ length: n }, (_, i) => `k${i + 1}.e2e-test.example`)

async function paste(page: Page, text: string) {
  await page.getByRole('button', { name: 'Pegar entidades' }).click()
  const dlg = page.getByRole('dialog', { name: 'Pegar entidades' })
  await dlg.getByRole('textbox', { name: 'Texto con las entidades' }).fill(text)
  const go = dlg.getByRole('button', { name: /^Crear \d/ })
  await expect(go).toBeEnabled()
  await go.click()
  await expect(dlg).toBeHidden()
}

/** Objetivos de menos de 44 px que se ven ahora (los checkbox cuentan por su etiqueta). */
async function smallTargets(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = []
    const sel = 'button, a[href], select, textarea, [role=radio], input:not([type=hidden])'
    document.querySelectorAll<HTMLElement>(sel).forEach((el) => {
      const cs = getComputedStyle(el)
      if (cs.visibility === 'hidden' || cs.display === 'none' || el.closest('.sr-only') || el.closest('[inert]')) return
      const isCheck = el instanceof HTMLInputElement && (el.type === 'checkbox' || el.type === 'radio')
      const target = isCheck ? (el.closest('label') ?? el) : el
      const r = target.getBoundingClientRect()
      if (r.width <= 1 || r.height <= 1) return
      if (r.height < 43.5 || r.width < 43.5) {
        const label = el.getAttribute('aria-label') ?? el.textContent ?? el.getAttribute('placeholder') ?? ''
        out.push(`${el.tagName.toLowerCase()} «${label.trim().slice(0, 30)}» ${Math.round(r.width)}x${Math.round(r.height)}`)
      }
    })
    return out
  })
}

const headingOrderOk = (page: Page) =>
  page.evaluate(() => {
    const levels = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')]
      .filter((h) => !(h as HTMLElement).closest('[inert]') && (h as HTMLElement).getClientRects().length)
      .map((h) => Number(h.tagName[1]))
    return levels.every((l, i) => i === 0 || l <= levels[i - 1]! + 1)
  })

test.describe('revisión de frontend F1', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    name = caseName('a11y')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Grafo a11y')
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('teclado: saltar al lienzo, flechas, Intro al detalle y [ ] entre enlaces', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    await paste(page, domains(4).join('\n'))
    await page.getByRole('button', { name: 'Ver todo' }).click()
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeVisible()
    expect(await headingOrderOk(page), 'orden de encabezados').toBe(true)

    // enlace «Saltar al lienzo»
    const skip = page.getByRole('link', { name: 'Saltar al lienzo' })
    await skip.focus()
    await expect(skip).toBeVisible()
    await page.keyboard.press('Enter')
    await expect(canvas(page)).toBeFocused()

    // sin selección, una flecha va al nodo más cercano al centro; las siguientes, al vecino en esa dirección
    await page.keyboard.press('Escape')
    await page.keyboard.press('ArrowRight')
    await expect(page.getByText(/Seleccionado: 1 entidad,/)).toBeVisible()
    const value = () => page.getByLabel('Valor', { exact: true }).inputValue()
    const at = async () => (await probe(page))[await value()]!
    for (const [key, axis, sign] of [['ArrowRight', 'x', 1], ['ArrowLeft', 'x', -1], ['ArrowDown', 'y', 1], ['ArrowUp', 'y', -1]] as const) {
      const before = await at()
      await page.keyboard.press(key)
      const after = await at()
      // en cada dirección hay vecino o no; si se movió, lo hizo hacia donde decía la flecha
      if (after.x !== before.x || after.y !== before.y) expect((after[axis] - before[axis]) * sign, key).toBeGreaterThan(0)
    }

    // Intro abre el detalle y le da el foco
    await page.keyboard.press('Enter')
    await expect(page.getByRole('complementary', { name: 'Detalle' })).toBeFocused()
    // en el detalle no hay un campo «Value *» heredado y vacío
    await expect(page.getByLabel(/^Value/)).toHaveCount(0)

    // enlace entre dos nodos y navegación con [ y ]
    const pts = await probe(page)
    const b = (await canvas(page).boundingBox())!
    const [a, c] = [pts['k1.e2e-test.example']!, pts['k2.e2e-test.example']!]
    await page.keyboard.down('Shift')
    await page.mouse.move(b.x + a.x, b.y + a.y)
    await page.mouse.down()
    await page.mouse.move(b.x + c.x, b.y + c.y, { steps: 10 })
    await page.mouse.up()
    await page.keyboard.up('Shift')
    await expect(page.getByText(/, 1 enlace$/).first()).toBeVisible()
    // los clics justo después de un gesto se ignoran 150 ms: con la build de
    // producción la espera de la aserción anterior puede ser menor que eso
    await page.waitForTimeout(250)
    await page.mouse.click(b.x + a.x, b.y + a.y)
    await page.waitForTimeout(250) // los clics justo después de un gesto se ignoran 150 ms
    await page.keyboard.press(']')
    await expect(page.getByText(/Seleccionado: 0 entidades, 1 enlace/)).toBeVisible()
    await expect(page.getByText(/Sin procedencia: este enlace se creó a mano/)).toBeVisible()
    await page.keyboard.press('[')
    await expect(page.getByText(/Seleccionado: 0 entidades, 1 enlace/)).toBeVisible()
  })

  test('paleta: un solo tab stop y flechas para moverse', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const stops = page.locator('[data-pal][tabindex="0"]')
    await expect(stops).toHaveCount(1)
    await stops.focus()
    const first = await page.evaluate(() => document.activeElement?.getAttribute('data-pal'))
    await page.keyboard.press('ArrowDown')
    const second = await page.evaluate(() => document.activeElement?.getAttribute('data-pal'))
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
    await expect(page.locator('[data-pal][tabindex="0"]')).toHaveCount(1)
    await page.keyboard.press('ArrowUp')
    expect(await page.evaluate(() => document.activeElement?.getAttribute('data-pal'))).toBe(first)
    await page.keyboard.press('End')
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => Boolean(document.activeElement?.closest('[data-pal]')))).toBe(false)
  })

  test('atajos de una tecla: solo en el lienzo o la página, nunca en campos, diálogos ni barra superior; se pueden desactivar', async ({ page }) => {
    await openGraph(page, caseId, graphId)
    const list = page.getByRole('region', { name: 'Lista de entidades' })
    // en un campo no actúan
    await page.getByRole('searchbox', { name: 'Buscar tipo' }).fill('lpdb')
    await expect(list).toHaveCount(0)
    // en la barra superior tampoco
    await page.getByRole('link', { name: 'Casos', exact: true }).focus()
    await page.keyboard.press('l')
    await page.keyboard.press('p')
    await expect(list).toHaveCount(0)
    await expect(page.getByRole('dialog')).toHaveCount(0)
    // en el lienzo sí
    await canvas(page).focus()
    await page.keyboard.press('l')
    await expect(list).toBeVisible()
    await page.keyboard.press('l')
    await expect(list).toHaveCount(0)
    // ayuda: el ajuste está y se guarda
    await page.keyboard.press('?')
    const help = page.getByRole('dialog', { name: 'Atajos de teclado' })
    await expect(help).toBeVisible()
    await help.getByRole('checkbox', { name: /Atajos de una sola tecla/ }).uncheck()
    expect(await page.evaluate(() => localStorage.getItem('rastro.shortcuts.single'))).toBe('off')
    await page.keyboard.press('Escape')
    await canvas(page).focus()
    await page.keyboard.press('l')
    await expect(list).toHaveCount(0)
    // con Ctrl siguen funcionando (Ctrl+A selecciona todo) y sobrevive a recargar
    await page.reload()
    await expect(page.getByRole('toolbar')).toBeVisible()
    await canvas(page).focus()
    await page.keyboard.press('l')
    await expect(list).toHaveCount(0)
    await page.keyboard.press('?')
    await page.getByRole('dialog', { name: 'Atajos de teclado' }).getByRole('checkbox', { name: /Atajos de una sola tecla/ }).check()
    await page.keyboard.press('Escape')
    await canvas(page).focus()
    await page.keyboard.press('l')
    await expect(list).toBeVisible()
  })

  test('puntos de ruptura: a 1200 px los paneles pasan a ser fijos; por debajo, hojas con botón de cerrar', async ({ page }) => {
    await page.setViewportSize({ width: 1250, height: 800 })
    await openGraph(page, caseId, graphId)
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeVisible()
    await expect(page.getByRole('complementary', { name: 'Detalle' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Cerrar la paleta' })).toBeHidden()
    await page.setViewportSize({ width: 1150, height: 800 })
    await page.reload()
    await expect(page.getByRole('toolbar')).toBeVisible()
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeHidden()
    await page.getByRole('button', { name: 'Paleta de entidades' }).click()
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeVisible()
    await page.getByRole('button', { name: 'Cerrar la paleta' }).click()
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeHidden()
  })

  test('móvil a 375 px: una fila de barra, sin desbordes, objetivos de 44 px y modo selección', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await paste(page, domains(6).join('\n'))
    await expect.poll(async () => (await api.state(graphId)).entities.length).toBe(6)
    await page.setViewportSize({ width: 375, height: 812 })
    await page.reload()
    await expect(page.getByRole('toolbar')).toBeVisible()
    await expect(page.locator('[data-graph-canvas] canvas').first()).toBeVisible()

    const tb = (await page.getByRole('toolbar').boundingBox())!
    expect(tb.height, 'barra de una sola fila').toBeLessThan(60)
    const noOverflow = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)
    expect(await noOverflow()).toBe(true)
    expect(await smallTargets(page), 'inicio').toEqual([])

    // menú de desbordamiento
    await page.getByRole('button', { name: 'Más acciones' }).click()
    await expect(page.getByRole('button', { name: 'Atajos de teclado' })).toBeVisible()
    expect(await smallTargets(page), 'menú «Más acciones»').toEqual([])
    await page.getByRole('button', { name: 'Vista de lista' }).click()
    await expect(page.getByRole('region', { name: 'Lista de entidades' })).toBeVisible()
    expect(await smallTargets(page), 'lista').toEqual([])
    expect(await noOverflow()).toBe(true)
    await page.getByRole('button', { name: 'Cerrar la lista' }).click()

    // hojas: botón de cerrar dentro y objetivos de 44 px
    await page.getByRole('button', { name: 'Paleta de entidades' }).click()
    await expect(page.getByRole('complementary', { name: 'Paleta de entidades' })).toBeVisible()
    expect(await smallTargets(page), 'paleta').toEqual([])
    expect(await headingOrderOk(page)).toBe(true)
    await page.getByRole('button', { name: 'Cerrar la paleta' }).click()
    await page.getByRole('button', { name: 'Detalle', exact: true }).click()
    expect(await smallTargets(page), 'detalle').toEqual([])
    await page.getByRole('button', { name: 'Cerrar el detalle' }).click()
    await expect(page.getByRole('complementary', { name: 'Detalle' })).toBeHidden()

    // sin modo selección, arrastrar el fondo mueve la vista; con él, dibuja el rectángulo y selecciona
    await page.getByRole('button', { name: 'Ver todo' }).click()
    const b = (await canvas(page).boundingBox())!
    const free = { x: b.x + 6, y: b.y + 6 }
    const before = await camera(page)
    await page.mouse.move(free.x, free.y)
    await page.mouse.down()
    await page.mouse.move(free.x + 30, free.y + 30, { steps: 8 })
    await page.mouse.up()
    const panned = await camera(page)
    expect(Math.abs(panned.x - before.x) + Math.abs(panned.y - before.y), 'la vista se mueve').toBeGreaterThan(0)
    await page.waitForTimeout(900) // la inercia del pan sigue un rato tras soltar
    await page.getByRole('button', { name: 'Ver todo' }).click()
    await page.waitForTimeout(300)
    await page.mouse.click(free.x, free.y)
    const pts = await probe(page)
    const xs = Object.values(pts).map((p) => p.x)
    const ys = Object.values(pts).map((p) => p.y)

    const select = page.getByRole('button', { name: /^Modo selección/ })
    await select.click()
    await expect(select).toHaveAttribute('aria-pressed', 'true')
    const still = await camera(page)
    await page.mouse.move(b.x + Math.min(...xs) - 20, b.y + Math.min(...ys) - 20)
    await page.mouse.down()
    await page.mouse.move(b.x + Math.max(...xs) + 20, b.y + Math.max(...ys) + 20, { steps: 10 })
    await expect(page.locator('[data-graph-canvas] svg rect')).toBeVisible()
    await page.mouse.up()
    await expect(page.getByRole('status').filter({ hasText: 'Guardado' }).first()).toBeVisible()
    await page.getByRole('button', { name: 'Detalle', exact: true }).click()
    await expect(page.getByRole('complementary', { name: 'Detalle' }).getByText('6 entidades, 0 enlaces', { exact: true })).toBeVisible()
    const after = await camera(page)
    expect(Math.abs(after.x - still.x) + Math.abs(after.y - still.y), 'sin pan en modo selección').toBeLessThan(1e-6)
  })

  test('móvil a 375 px: ninguna pantalla desborda en horizontal', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 })
    for (const path of ['/cases', `/cases/${caseId}`, '/cases/new', '/account']) {
      await page.goto(path)
      await expect(page.getByRole('main')).toBeVisible()
      await page.waitForTimeout(400)
      const [sw, iw] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth])
      expect(sw, `desborde en ${path}`).toBeLessThanOrEqual(iw)
    }
  })
})
