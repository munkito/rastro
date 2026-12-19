import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { inflateRawSync } from 'node:zlib'
import { caseName, credentials, expect, openGraph, test } from './fixtures'
import type { Api } from './fixtures'
import type { Page } from '@playwright/test'

/**
 * F4a de extremo a extremo contra la pila real: importar un CSV con el asistente (y deshacerlo), exportar `.rastro`
 * y reimportarlo en un grafo nuevo, exportar GraphML y que un `viewer` no vea importar ni exportar.
 * Datos de documentación (`*.example`, 192.0.2.x, 198.51.100.x).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const CSV = [
  'dominio;ip',
  'alfa.example;192.0.2.10',
  'beta.example;192.0.2.11',
  'gamma.example;198.51.100.7',
  'delta.example;999.999.1.1', // IP inválida: la fila se salta
  'epsilon.example;203.0.113.5',
].join('\n')

const tmp = () => mkdtempSync(path.join(tmpdir(), 'rastro-f4a-'))

/** Nombres de los ficheros de un ZIP leyendo su directorio central (sin dependencias). */
function zipNames(buf: Buffer): string[] {
  const names: string[] = []
  let i = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]))
  expect(i, 'fin de directorio ZIP').toBeGreaterThanOrEqual(0)
  const count = buf.readUInt16LE(i + 10)
  i = buf.readUInt32LE(i + 16)
  for (let n = 0; n < count; n++) {
    const nl = buf.readUInt16LE(i + 28)
    names.push(buf.subarray(i + 46, i + 46 + nl).toString('utf8'))
    i += 46 + nl + buf.readUInt16LE(i + 30) + buf.readUInt16LE(i + 32)
  }
  return names
}

/** Contenido de un fichero del ZIP (almacenado o deflate). */
function zipRead(buf: Buffer, name: string): string {
  let i = buf.readUInt32LE(buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06])) + 16)
  while (buf.readUInt32LE(i) === 0x02014b50) {
    const nl = buf.readUInt16LE(i + 28)
    if (buf.subarray(i + 46, i + 46 + nl).toString('utf8') === name) {
      const method = buf.readUInt16LE(i + 10)
      const size = buf.readUInt32LE(i + 20)
      const lh = buf.readUInt32LE(i + 42)
      const start = lh + 30 + buf.readUInt16LE(lh + 26) + buf.readUInt16LE(lh + 28)
      const raw = buf.subarray(start, start + size)
      return (method === 0 ? raw : inflateRawSync(raw)).toString('utf8')
    }
    i += 46 + nl + buf.readUInt16LE(i + 30) + buf.readUInt16LE(i + 32)
  }
  throw new Error(`no hay ${name} en el ZIP`)
}

async function seed(api: Api, graphId: string): Promise<string[]> {
  const values = ['one.example', 'two.example', 'three.example', '192.0.2.21', '198.51.100.22']
  const entities = values.map((value, k) => ({
    tmp_id: `e${k}`,
    type_id: value.endsWith('.example') ? 'rastro.Domain' : 'rastro.IPv4Address',
    value,
    x: k * 120,
    y: (k % 2) * 90,
  }))
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: 0, ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities } }] },
  })
  expect(r.ok(), 'entidades').toBeTruthy()
  const st = await api.state(graphId)
  const id = Object.fromEntries(st.entities.map((e) => [e.value, e.id]))
  const links = [
    { tmp_id: 'l0', source_id: id['one.example']!, target_id: id['192.0.2.21']! },
    { tmp_id: 'l1', source_id: id['two.example']!, target_id: id['198.51.100.22']! },
  ]
  const r2 = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: { base_version: st.version, ops: [{ op_id: crypto.randomUUID(), type: 'add_links', payload: { links } }] },
  })
  expect(r2.ok(), 'enlaces').toBeTruthy()
  return values
}

const fileMenu = (page: Page) => page.getByRole('button', { name: 'Archivo', exact: true })

async function openFileMenu(page: Page) {
  await fileMenu(page).click()
  await expect(page.getByRole('menu', { name: 'Archivo' })).toBeVisible()
}

/** Descarga con un clic en el menú «Archivo» y devuelve el contenido y el nombre. */
async function download(page: Page, item: string, then?: () => Promise<void>) {
  await openFileMenu(page)
  const waiting = page.waitForEvent('download')
  await page.getByRole('menuitem', { name: item }).click()
  if (then) await then()
  const dl = await waiting
  const file = path.join(tmp(), dl.suggestedFilename())
  await dl.saveAs(file)
  return { file, name: dl.suggestedFilename(), data: readFileSync(file) }
}

type Probe = { __rastro: { labels(): string[]; allScreen(): Record<string, unknown> } }

test.describe('F4a: importar y exportar', () => {
  let caseId = ''
  let graphId = ''
  let name = ''

  test.beforeEach(async ({ api }) => {
    name = caseName('f4a')
    caseId = (await api.createCase(name)).id
    graphId = await api.createGraph(caseId, 'Importación e2e')
  })
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name)
  })

  test('importar un CSV con el asistente, ver el resumen y deshacerlo de una vez', async ({ page, api }) => {
    const csv = path.join(tmp(), 'dominios.csv')
    writeFileSync(csv, CSV)
    await openGraph(page, caseId, graphId)
    await openFileMenu(page)
    await page.getByRole('menuitem', { name: 'Importar…' }).click()
    const dlg = page.getByRole('dialog', { name: 'Importar datos' })
    await dlg.getByLabel('Fichero que importar').setInputFiles(csv)

    await expect(dlg.getByText('Cómo leer «dominios.csv»')).toBeVisible()
    // columna 1 (dominio) → Dominio; columna 2 (ip) → Dirección IPv4
    await dlg.getByLabel('Qué es la columna dominio').selectOption('entity')
    await dlg.getByLabel('Tipo de entidad de la columna dominio').selectOption('rastro.Domain')
    await dlg.getByLabel('Qué es la columna ip').selectOption('entity')
    await dlg.getByLabel('Tipo de entidad de la columna ip').selectOption('rastro.IPv4Address')
    await dlg.getByRole('button', { name: 'Añadir enlace' }).click()
    await dlg.getByLabel('Columna de origen (Enlace 1)').selectOption({ label: 'dominio' })
    await dlg.getByLabel('Columna de destino (Enlace 1)').selectOption({ label: 'ip' })
    await dlg.getByLabel('Etiqueta del enlace (Enlace 1)').fill('resuelve')
    await dlg.getByRole('button', { name: 'Importar', exact: true }).click()

    await expect(dlg.getByText('Importación terminada')).toBeVisible({ timeout: 60_000 })
    const sum = (label: string) => dlg.locator('dt', { hasText: label }).locator('xpath=following-sibling::dd[1]')
    await expect(sum('Entidades nuevas')).toHaveText('9') // 5 dominios + 4 IPs: en la fila inválida entra el dominio y se salta la IP
    await expect(sum('Enlaces nuevos')).toHaveText('4')
    // solo la IP inválida; el enlace de esa fila va como aviso, no cuenta dos veces
    await expect(sum('Elementos saltados')).toHaveText('1')
    await expect(dlg.getByText(/Enlaces que no entran porque se saltó uno de sus extremos: 1/)).toBeVisible()
    await expect(dlg.getByText('Fila 5: «999.999.1.1» no es válido como Dirección IPv4')).toBeVisible()
    await expect(dlg.getByText(/Un solo «Deshacer»/)).toBeVisible()

    const st = await api.state(graphId)
    expect(st.entities.map((e) => e.value).sort()).toEqual(
      ['alfa.example', 'beta.example', 'gamma.example', 'delta.example', 'epsilon.example', '192.0.2.10', '192.0.2.11', '198.51.100.7', '203.0.113.5'].sort(),
    )
    expect(st.links).toHaveLength(4)

    await dlg.getByRole('button', { name: 'Cerrar', exact: true }).click()
    await expect(dlg).toBeHidden()
    await expect(page.getByRole('status').filter({ hasText: /entidades/ }).first()).toBeVisible()
    // colocado y encuadrado: se leen todas las etiquetas y cada dominio queda junto a su IP
    const missing = () =>
      page.evaluate(() => {
        const p = (window as unknown as Probe).__rastro
        const shown = new Set(p.labels())
        return Object.keys(p.allScreen()).filter((k) => !shown.has(k))
      })
    await expect.poll(missing, { message: 'etiquetas sin dibujar tras importar', timeout: 6000 }).toEqual([])
    const placed = await api.state(graphId)
    const at = new Map(placed.entities.map((e) => [e.id, e]))
    const dist = (a: string, b: string) => Math.hypot(at.get(a)!.x - at.get(b)!.x, at.get(a)!.y - at.get(b)!.y)
    const all = placed.entities.flatMap((a) => placed.entities.filter((b) => a.id < b.id).map((b) => dist(a.id, b.id)))
    const mean = all.reduce((x, y) => x + y, 0) / all.length
    for (const l of placed.links) expect(dist(l.source_id, l.target_id), 'dominio junto a su IP').toBeLessThan(mean * 0.6)
    // un solo «Deshacer» quita toda la importación
    const undo = page.getByRole('button', { name: 'Deshacer', exact: true })
    await expect(undo).toBeEnabled()
    await undo.click()
    await expect.poll(async () => (await api.state(graphId)).entities.length).toBe(0)
    await expect.poll(async () => (await api.state(graphId)).links.length).toBe(0)
    // la colocación no dejó un paso propio en deshacer
    await expect(undo).toBeDisabled()
  })

  test('exportar .rastro (ZIP con manifiesto) y volver a importarlo en un grafo nuevo', async ({ page, api }) => {
    const values = await seed(api, graphId)
    await openGraph(page, caseId, graphId)
    const out = await download(page, 'Exportar como .rastro…', async () => {
      const dlg = page.getByRole('dialog', { name: 'Exportar como .rastro' })
      await expect(dlg.getByText(/datos personales/)).toBeVisible()
      await dlg.getByRole('button', { name: 'Exportar', exact: true }).click()
    })
    expect(out.name).toMatch(/\.rastro$/)
    expect(out.data.subarray(0, 2).toString()).toBe('PK')
    const names = zipNames(out.data)
    expect(names).toEqual(expect.arrayContaining(['manifest.json', 'graph.json']))
    expect(JSON.parse(zipRead(out.data, 'manifest.json'))).toBeTruthy()
    expect(zipRead(out.data, 'graph.json')).toContain('one.example')
    await expect(page.getByText(/^Descargado «/)).toBeVisible()

    // página del caso → «Importar en un grafo nuevo» con ese fichero
    await page.goto(`/cases/${caseId}`)
    await page.getByLabel('Fichero con el que crear el grafo').setInputFiles(out.file)
    const dlg = page.getByRole('dialog', { name: 'Importar datos' })
    await expect(dlg.getByText('Importación terminada')).toBeVisible({ timeout: 60_000 })
    await expect(dlg.locator('dt', { hasText: 'Entidades nuevas' }).locator('xpath=following-sibling::dd[1]')).toHaveText(String(values.length))
    const open = dlg.getByRole('link', { name: 'Abrir el grafo' })
    const fresh = { id: /\/graphs\/([0-9a-f-]{36})$/.exec((await open.getAttribute('href')) ?? '')?.[1] ?? '' }
    expect(fresh.id, 'grafo nuevo').not.toBe('')
    expect(fresh.id).not.toBe(graphId)
    await open.click()
    await expect(page.getByRole('toolbar')).toBeVisible()
    await expect.poll(async () => (await api.state(fresh.id)).entities.map((e) => e.value).sort()).toEqual([...values].sort())
    expect((await api.state(fresh.id)).links).toHaveLength(2)
  })

  test('exportar GraphML: XML con los nodos del grafo', async ({ page, api }) => {
    const values = await seed(api, graphId)
    await openGraph(page, caseId, graphId)
    const out = await download(page, 'Exportar como GraphML')
    expect(out.name).toMatch(/\.graphml$/)
    const xml = out.data.toString('utf8')
    expect(xml.trimStart()).toMatch(/^<\?xml/)
    expect(xml).toContain('<graphml')
    expect((xml.match(/<node\b/g) ?? []).length).toBe(values.length)
    expect((xml.match(/<edge\b/g) ?? []).length).toBe(2)
    for (const v of values) expect(xml).toContain(v)
  })

  test('un viewer no ve las opciones de importar ni exportar datos', async ({ page, api, browser }) => {
    test.skip(!credentials().user, 'sin credenciales')
    const suffix = Date.now().toString(36)
    const viewer = `e2e-viewer-${suffix}`
    const password = `Vw${suffix}Aa1-${crypto.randomUUID().slice(0, 8)}`
    const mk = await api.req.post('/api/users', { headers: CSRF, data: { username: viewer, password, role: 'viewer' } })
    test.skip(!mk.ok(), 'la cuenta de pruebas no puede crear usuarios (hace falta admin)')
    const u = (await mk.json()) as { id: string }
    try {
      const m = await api.req.put(`/api/cases/${caseId}/members/${u.id}`, { headers: CSRF, data: { role: 'viewer' } })
      expect(m.ok(), 'miembro viewer').toBeTruthy()
      await seed(api, graphId)
      const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'es-ES', viewport: { width: 1440, height: 900 } })
      try {
        await ctx.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
        const vp = await ctx.newPage()
        const login = await ctx.request.post(new URL('/api/auth/login', page.url() === 'about:blank' ? 'https://localhost' : page.url()).toString(), {
          headers: CSRF,
          data: { username: viewer, password },
        })
        expect(login.ok(), 'login del viewer').toBeTruthy()
        await openGraph(vp, caseId, graphId)
        // desde F4b el lector tiene «Archivo», pero solo con «Exportar imagen…» (F4b-03)
        await vp.getByRole('button', { name: 'Archivo', exact: true }).click()
        await expect(vp.getByRole('menuitem')).toHaveText(['Exportar imagen…'])
        await vp.keyboard.press('Escape')
        // y la API también se lo niega
        const ex = await ctx.request.get(new URL(`/api/graphs/${graphId}/export?format=core.graphml`, vp.url()).toString())
        expect(ex.status()).toBe(403)
        // la página del caso tampoco ofrece «Importar en un grafo nuevo»
        await vp.goto(`/cases/${caseId}`)
        await expect(vp.getByRole('heading', { name })).toBeVisible()
        await expect(vp.getByRole('button', { name: 'Importar en un grafo nuevo' })).toHaveCount(0)
      } finally {
        await ctx.close()
      }
    } finally {
      await api.req.patch(`/api/users/${u.id}`, { headers: CSRF, data: { disabled: true } })
    }
  })
})
