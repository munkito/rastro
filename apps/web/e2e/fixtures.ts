import { expect, test as base } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'

/** Credenciales: solo del entorno, nunca de un fichero. */
export function credentials(): { user: string; password: string } {
  const user = process.env.RASTRO_E2E_USER
  const password = process.env.RASTRO_E2E_PASSWORD
  if (!user || !password) throw new Error('Faltan RASTRO_E2E_USER y RASTRO_E2E_PASSWORD')
  return { user, password }
}

const CSRF = { 'X-Rastro-CSRF': '1' }

export interface ApiEntity {
  id: string
  type_id: string
  value: string
  value_norm?: string
  x: number
  y: number
}
export interface ApiState {
  version: number
  entities: ApiEntity[]
  links: { id: string; source_id: string; target_id: string }[]
}

/** Cliente mínimo de la API para preparar y limpiar casos (comparte la sesión del navegador). */
export class Api {
  constructor(readonly req: APIRequestContext) {}

  async login(): Promise<void> {
    const { user, password } = credentials()
    const r = await this.req.post('/api/auth/login', { headers: CSRF, data: { username: user, password } })
    expect(r.ok(), 'login por API').toBeTruthy()
  }

  async createCase(name: string): Promise<{ id: string; name: string }> {
    const next = new Date()
    next.setFullYear(next.getFullYear() + 1)
    const r = await this.req.post('/api/cases', {
      headers: CSRF,
      data: {
        name,
        description: '',
        purpose: 'Prueba automática de extremo a extremo del grafo',
        legal_basis: 'internal_security',
        balancing_text: null,
        review_date: null,
        retention_until: next.toISOString().slice(0, 10),
        tags: ['e2e'],
      },
    })
    expect(r.ok(), 'crear caso').toBeTruthy()
    return (await r.json()) as { id: string; name: string }
  }

  async createGraph(caseId: string, name: string): Promise<string> {
    const r = await this.req.post(`/api/cases/${caseId}/graphs`, { headers: CSRF, data: { name } })
    expect(r.ok(), 'crear grafo').toBeTruthy()
    return ((await r.json()) as { id: string }).id
  }

  async state(graphId: string): Promise<ApiState> {
    const r = await this.req.get(`/api/graphs/${graphId}/state`)
    expect(r.ok(), 'estado del grafo').toBeTruthy()
    return (await r.json()) as ApiState
  }

  async deleteCase(id: string, name: string): Promise<void> {
    await this.req.delete(`/api/cases/${id}`, { headers: CSRF, params: { confirm: name } })
  }

  /** Borra los casos `e2e-*` que hayan quedado de ejecuciones anteriores. */
  async sweep(): Promise<void> {
    const r = await this.req.get('/api/cases', { params: { limit: '500' } })
    if (!r.ok()) return
    for (const c of (await r.json()) as { id: string; name: string }[]) if (c.name.startsWith('e2e-')) await this.deleteCase(c.id, c.name)
  }
}

export const caseName = (tag: string) => `e2e-${tag}-${Date.now().toString(36)}`

export const test = base.extend<{ api: Api }>({
  // la sonda de sigma (`window.__rastro`) solo se activa con esta marca
  page: async ({ page }, done) => {
    await page.addInitScript(() => localStorage.setItem('rastro.e2e', '1'))
    await done(page)
  },
  api: async ({ page }, done) => {
    const api = new Api(page.context().request)
    await api.login()
    await done(api)
  },
})
export { expect }

/**
 * Píxeles del lienzo distintos del fondo (el color más frecuente). Se mide sobre una captura, que
 * incluye lo que sigma ha dibujado en el WebGL: 0 significa lienzo en blanco.
 */
export async function canvasInk(page: Page): Promise<number> {
  const png = await page.locator('[data-graph-canvas]').screenshot()
  return page.evaluate(async (b64) => {
    const img = new Image()
    img.src = `data:image/png;base64,${b64}`
    await img.decode()
    const c = document.createElement('canvas')
    c.width = img.width
    c.height = img.height
    const g = c.getContext('2d')!
    g.drawImage(img, 0, 0)
    const d = g.getImageData(0, 0, c.width, c.height).data
    const hist = new Map<number, number>()
    for (let i = 0; i < d.length; i += 4) {
      const k = (d[i]! << 16) | (d[i + 1]! << 8) | d[i + 2]!
      hist.set(k, (hist.get(k) ?? 0) + 1)
    }
    let top = 0
    for (const n of hist.values()) if (n > top) top = n
    return d.length / 4 - top
  }, png.toString('base64'))
}

/** Abre la página del grafo ya logueada y espera a que la barra y el lienzo estén listos. */
export async function openGraph(page: Page, caseId: string, graphId: string): Promise<void> {
  await page.goto(`/cases/${caseId}/graphs/${graphId}`)
  await expect(page.getByRole('toolbar')).toBeVisible()
  await expect(page.locator('[data-graph-canvas] canvas').first()).toBeVisible()
}
