import { canvasInk, caseName, credentials, expect, openGraph, test } from './fixtures'
import type { Api, ApiEntity } from './fixtures'
import type { Page } from '@playwright/test'

/**
 * Criterios de aceptación de F1 sobre el navegador real (Chromium con GPU). Cada escenario crea su
 * propio caso `e2e-*` y lo borra al terminar.
 */

const canvas = (page: Page) => page.locator('[data-graph-canvas]')

async function box(page: Page) {
  const b = await canvas(page).boundingBox()
  if (!b) throw new Error('sin lienzo')
  return b
}

/** Entidades del grafo en el servidor, esperando a que haya `n` (la escritura es asíncrona). */
async function serverEntities(api: Api, graphId: string, n: number, timeout = 30_000): Promise<ApiEntity[]> {
  let last: ApiEntity[] = []
  await expect
    .poll(async () => (last = (await api.state(graphId)).entities).length, { timeout })
    .toBe(n)
  return last
}

/** Posición en pantalla de un nodo, vía el `data` que sigma deja en el DOM (si no, por la API del grafo). */
async function nodeScreen(page: Page, value: string) {
  return page.evaluate((v) => {
    const w = window as unknown as { __rastro?: { screenOf(value: string): { x: number; y: number } | null } }
    return w.__rastro?.screenOf(v) ?? null
  }, value)
}

/** Pega texto con el diálogo «Pegar entidades» y espera a que el botón de crear esté listo. */
async function pasteText(page: Page, text: string): Promise<void> {
  await page.getByRole('button', { name: 'Pegar entidades' }).click()
  const dlg = page.getByRole('dialog', { name: 'Pegar entidades' })
  await dlg.getByRole('textbox', { name: 'Texto con las entidades' }).fill(text)
  const go = dlg.getByRole('button', { name: /^Crear \d/ })
  await expect(go).toBeEnabled({ timeout: 20_000 })
  await go.click()
  await expect(dlg).toBeHidden()
}

/** Posiciones en pantalla (coordenadas de página) de los nodos con esas etiquetas. */
async function nodePoints(page: Page, values: string[]) {
  const b = await box(page)
  const all = await page.evaluate(() => (window as unknown as { __rastro: { allScreen(): Record<string, { x: number; y: number }> } }).__rastro.allScreen())
  return values.map((v) => {
    const p = all[v]
    if (!p) throw new Error(`nodo ${v} no está en el grafo`)
    return { x: b.x + p.x, y: b.y + p.y }
  })
}

const domains = (n: number) => Array.from({ length: n }, (_, i) => `n${i + 1}.e2e-test.example`)

/** Arrastre con ratón real: pasos intermedios para que sigma y los gestos vean varios `pointermove`. */
async function drag(page: Page, path: { x: number; y: number }[], mods: string[] = []) {
  for (const m of mods) await page.keyboard.down(m)
  await page.mouse.move(path[0]!.x, path[0]!.y)
  await page.mouse.down()
  for (const p of path.slice(1)) await page.mouse.move(p.x, p.y, { steps: 12 })
  return async () => {
    await page.mouse.up()
    for (const m of mods) await page.keyboard.up(m)
  }
}

test.describe('grafo F1', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    name = caseName('f1')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Grafo e2e')
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('1. login, crear caso y abrir el grafo; un tipo arrastrado al lienzo vacío queda a la vista', async ({ page, api }) => {
    // El caso del `beforeEach` ya existe; aquí se hace el recorrido de la interfaz con otro nuevo.
    await page.context().clearCookies()
    const { user, password } = credentials()
    await page.goto('/login')
    await page.getByLabel('Usuario').fill(user)
    await page.getByLabel('Contraseña').fill(password)
    await page.getByRole('button', { name: 'Entrar' }).click()
    await expect(page).toHaveURL(/\/cases/)

    const ui = caseName('ui')
    await page.getByRole('link', { name: 'Nuevo caso' }).click()
    await page.getByLabel(/^Nombre\b/).fill(ui)
    await page.getByLabel(/^Finalidad/).fill('Prueba automática de extremo a extremo')
    await page.getByLabel(/^Base jurídica/).selectOption({ index: 1 })
    const next = new Date()
    next.setFullYear(next.getFullYear() + 1)
    await page.getByLabel(/^Conservar hasta/).fill(next.toISOString().slice(0, 10))
    await page.getByRole('button', { name: 'Crear caso' }).click()
    await expect(page.getByRole('heading', { name: ui })).toBeVisible()
    const uiCase = page.url().split('/cases/')[1]!.split(/[/?#]/)[0]!
    try {
      await page.getByLabel('Nombre del grafo').fill('Grafo de la interfaz')
      await page.getByRole('button', { name: 'Crear grafo' }).click()
      await page.getByRole('link', { name: /Grafo de la interfaz/ }).click()
      await expect(page.getByRole('toolbar')).toBeVisible()
      await expect(page.locator('[data-graph-canvas] canvas').first()).toBeVisible()

      // Lienzo vacío: arrastrar «Dominio» a un punto lejos del centro y comprobar que el nodo cae a la vista.
      const b = await box(page)
      const target = { x: b.width * 0.7, y: b.height * 0.3 }
      await page.getByRole('button', { name: /^Dominio/ }).dragTo(canvas(page), { targetPosition: target })
      await expect(page.getByRole('status').filter({ hasText: '1 entidad' }).first()).toBeVisible()
      const gid = page.url().split('/graphs/')[1]!.split(/[/?#]/)[0]!
      const [e] = await serverEntities(api, gid, 1)
      const p = await nodeScreen(page, e!.value)
      expect(p, 'posición en pantalla del nodo').not.toBeNull()
      expect(p!.x).toBeGreaterThan(0)
      expect(p!.x).toBeLessThan(b.width)
      expect(p!.y).toBeGreaterThan(0)
      expect(p!.y).toBeLessThan(b.height)
      // y cae donde se soltó (±40 px)
      expect(Math.abs(p!.x - target.x)).toBeLessThan(40)
      expect(Math.abs(p!.y - target.y)).toBeLessThan(40)
      expect(await canvasInk(page)).toBeGreaterThan(50)
    } finally {
      await api.deleteCase(uiCase, ui)
    }
  })

  test('2. pegar 1.000 líneas mezcladas: en menos de 3 s el servidor tiene 1.000 entidades del tipo correcto', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    const lines: string[] = []
    for (let i = 0; i < 1000; i++) {
      lines.push(i % 3 === 0 ? `10.${i >> 8}.${i & 255}.7` : i % 3 === 1 ? `host${i}.e2e-test.example` : `user${i}@e2e-test.example`)
    }
    const dlg = page.getByRole('dialog', { name: 'Pegar entidades' })
    await page.getByRole('button', { name: 'Pegar entidades' }).click()
    await dlg.getByRole('textbox', { name: 'Texto con las entidades' }).fill(lines.join('\n'))
    const go = dlg.getByRole('button', { name: /^Crear 1\.?000 entidades$/ })
    await expect(go).toBeEnabled({ timeout: 20_000 })
    const t0 = Date.now()
    await go.click()
    let n = 0
    while (n < 1000 && Date.now() - t0 < 20_000) {
      n = (await api.state(graphId)).entities.length
      if (n < 1000) await page.waitForTimeout(50)
    }
    const ms = Date.now() - t0
    console.log(`pegado de 1.000 líneas: ${ms} ms hasta que GET /state tiene ${n} entidades`)
    expect(n).toBe(1000)
    expect(ms, 'tiempo del pegado hasta el servidor').toBeLessThan(3000)
    const st = await api.state(graphId)
    const kind = (v: string) => (v.includes('@') ? 'email' : /^10\./.test(v) ? 'ip' : 'domain')
    const types: Record<string, Set<string>> = { ip: new Set(), domain: new Set(), email: new Set() }
    for (const e of st.entities) types[kind(e.value)]!.add(e.type_id)
    expect([...types.ip!].join()).toMatch(/IPv4/)
    expect([...types.domain!].join()).toMatch(/Domain$/)
    expect([...types.email!].join()).toMatch(/Email/)
    for (const k of Object.keys(types)) expect(types[k]!.size, `un solo tipo para ${k}`).toBe(1)
    // y la rejilla deja al menos 120 px entre nodos vecinos (etiquetas legibles)
    const xs = [...new Set(st.entities.map((e) => Math.round(e.x)))].sort((a, b) => a - b)
    const gaps = xs.slice(1).map((x, i) => x - xs[i]!)
    expect(Math.min(...gaps)).toBeGreaterThanOrEqual(120)
  })

  test('3. rectángulo, lazo y Mayús+arrastrar para enlazar, con ratón real', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await pasteText(page, domains(6).join('\n'))
    await serverEntities(api, graphId, 6)
    await page.getByRole('button', { name: 'Ver todo' }).click()
    const b = await box(page)
    await page.mouse.click(b.x + 5, b.y + 5) // quita la selección que deja el pegado
    await expect(page.getByText(/Seleccionado:/)).toHaveCount(0)
    const pts = await nodePoints(page, domains(6))
    const xs = pts.map((p) => p.x)
    const ys = pts.map((p) => p.y)
    const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    const midY = (minY + maxY) / 2

    const cam0 = await page.evaluate(() => (window as unknown as { __rastro: { camera(): { x: number; y: number } } }).__rastro.camera())
    // rectángulo (Mayús + arrastrar en el fondo) alrededor de la fila de arriba (3 nodos)
    const finish = await drag(page, [
      { x: minX - 40, y: minY - 40 },
      { x: maxX + 40, y: midY - 20 },
    ], ['Shift'])
    await expect(page.locator('[data-graph-canvas] svg rect')).toBeVisible()
    await finish()
    await expect(page.getByText(/Seleccionado: 3 entidades/)).toBeVisible()
    expect(await canvasInk(page)).toBeGreaterThan(50)
    await page.waitForTimeout(900) // la inercia del pan, si la hubiera, ya habría movido la cámara
    const cam1 = await page.evaluate(() => (window as unknown as { __rastro: { camera(): { x: number; y: number } } }).__rastro.camera())
    expect(Math.abs(cam1.x - cam0.x) + Math.abs(cam1.y - cam0.y), 'el rectángulo no mueve la vista').toBeLessThan(1e-6)

    // lazo (Alt + arrastrar) alrededor de la fila de abajo
    await page.mouse.click(b.x + 5, b.y + 5)
    const lasso = [
      { x: minX - 40, y: midY + 20 },
      { x: maxX + 40, y: midY + 20 },
      { x: maxX + 40, y: maxY + 40 },
      { x: minX - 40, y: maxY + 40 },
      { x: minX - 40, y: midY + 20 },
    ]
    const endLasso = await drag(page, lasso, ['Alt'])
    await expect(page.locator('[data-graph-canvas] svg polygon')).toBeVisible()
    await endLasso()
    await expect(page.getByText(/Seleccionado: 3 entidades/)).toBeVisible()

    // enlazar: Mayús + arrastrar de un nodo a otro
    await page.mouse.click(b.x + 5, b.y + 5)
    const endLink = await drag(page, [pts[0]!, pts[1]!], ['Shift'])
    await expect(page.locator('[data-graph-canvas] svg line')).toBeAttached()
    await endLink()
    await expect(page.getByText(/1 enlace(?!s)/).first()).toBeVisible()
    await expect.poll(async () => (await api.state(graphId)).links.length).toBe(1)
    // la vista no se movió por el gesto (la cámara no hizo pan)
    const after = await nodePoints(page, domains(6))
    expect(Math.abs(after[2]!.x - pts[2]!.x)).toBeLessThan(2)

    // dos clics rápidos sobre nodos distintos no son un doble clic (no abren el editor)
    await page.mouse.click(pts[2]!.x, pts[2]!.y)
    await page.mouse.click(pts[3]!.x, pts[3]!.y)
    await page.waitForTimeout(500)
    await expect(page.getByLabel('Valor de la entidad')).toHaveCount(0)
  })

  test('4. editar un valor, deshacer y rehacer', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await pasteText(page, 'antes.e2e-test.example')
    await serverEntities(api, graphId, 1)
    await page.getByRole('button', { name: 'Ver todo' }).click()
    const [p] = await nodePoints(page, ['antes.e2e-test.example'])
    // doble clic sobre el mismo nodo: edición en el sitio
    await page.mouse.dblclick(p!.x, p!.y)
    const edit = page.getByLabel('Valor de la entidad')
    await expect(edit).toBeVisible()
    await edit.fill('despues.e2e-test.example')
    await edit.press('Enter')
    await expect.poll(async () => (await api.state(graphId)).entities[0]?.value).toBe('despues.e2e-test.example')
    await page.getByRole('button', { name: 'Deshacer' }).click()
    await expect.poll(async () => (await api.state(graphId)).entities[0]?.value).toBe('antes.e2e-test.example')
    await page.getByRole('button', { name: 'Rehacer' }).click()
    await expect.poll(async () => (await api.state(graphId)).entities[0]?.value).toBe('despues.e2e-test.example')
    // por el panel de detalle
    await page.getByLabel('Valor', { exact: true }).fill('panel.e2e-test.example')
    await page.getByLabel('Valor', { exact: true }).press('Enter')
    await expect.poll(async () => (await api.state(graphId)).entities[0]?.value).toBe('panel.e2e-test.example')
  })

  test('5. al recargar todo persiste', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await pasteText(page, domains(3).join('\n'))
    await serverEntities(api, graphId, 3)
    await page.getByRole('button', { name: 'Ver todo' }).click()
    const pts = await nodePoints(page, domains(3))
    const end = await drag(page, [pts[0]!, pts[1]!], ['Shift'])
    await end()
    await expect.poll(async () => (await api.state(graphId)).links.length).toBe(1)
    const before = await api.state(graphId)
    await page.reload()
    await expect(page.getByText(/3 entidades, 1 enlace/).first()).toBeVisible()
    const after = await api.state(graphId)
    expect(after.entities.map((e) => [e.value, e.x, e.y]).sort()).toEqual(before.entities.map((e) => [e.value, e.x, e.y]).sort())
    expect(after.links).toHaveLength(1)
    expect(await canvasInk(page)).toBeGreaterThan(50)
  })

  test('6. fusión: EJEMPLO.COM. con ejemplo.com ya en el grafo da una sola entidad', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await pasteText(page, 'ejemplo.com')
    await serverEntities(api, graphId, 1)
    await pasteText(page, 'EJEMPLO.COM.')
    await expect(page.getByText(/se fundi/).first()).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText(/Pegado: 0 entidades nuevas/)).toBeVisible()
    await page.waitForTimeout(500)
    const st = await api.state(graphId)
    expect(st.entities).toHaveLength(1)
    await expect(page.getByText(/^1 entidad, 0 enlaces$/).first()).toBeVisible()
  })

  test('7. abrir la lista con el lienzo visible no lo deja en blanco', async ({ page, api }) => {
    await openGraph(page, caseId, graphId)
    await pasteText(page, domains(12).join('\n'))
    await serverEntities(api, graphId, 12)
    await page.getByRole('button', { name: 'Ver todo' }).click()
    await expect.poll(() => canvasInk(page)).toBeGreaterThan(200)
    await page.getByRole('button', { name: 'Vista de lista' }).click()
    await expect(page.getByRole('region', { name: 'Lista de entidades' })).toBeVisible()
    await page.waitForTimeout(400)
    expect(await canvasInk(page), 'lienzo tras abrir la lista').toBeGreaterThan(200)
    await page.getByRole('button', { name: 'Cerrar la lista' }).click()
    await page.waitForTimeout(400)
    expect(await canvasInk(page), 'lienzo tras cerrarla').toBeGreaterThan(200)
    await page.setViewportSize({ width: 1100, height: 700 })
    await page.waitForTimeout(500)
    expect(await canvasInk(page), 'lienzo tras redimensionar').toBeGreaterThan(200)
  })
})
