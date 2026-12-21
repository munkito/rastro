/**
 * Servidor falso de la API de machines para las pruebas de componentes (docs/api/F5.md). Responde por
 * «MÉTODO ruta» (la primera que empiece igual) y apunta cada llamada.
 */
import axe from 'axe-core'
import { vi } from 'vitest'
import type { User } from '@/lib/types'

export interface Call {
  url: string
  method: string
  body: unknown
}
export type Reply = { status?: number; body?: unknown }
export type Route = Reply | ((c: Call) => Reply | Promise<Reply>)

export const me = (role: User['role'] = 'analyst', id = 'u1'): User => ({
  id, username: 'ana', role, mfa_enabled: false, disabled: false, locale: 'es', created_at: '2026-01-01T00:00:00Z',
})

export function fakeServer(routes: Record<string, Route>) {
  const calls: Call[] = []
  const all: Record<string, Route> = { 'GET /api/auth/me': { body: me() }, 'GET /api/transforms': { body: [] }, 'GET /api/catalog': { body: { version: '1', types: [] } }, ...routes }
  const keys = Object.keys(all).sort((a, b) => b.length - a.length)
  const fn = vi.fn(async (u: string | URL | Request, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const url = String(u)
    const call = { url, method, body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body }
    calls.push(call)
    const key = keys.find((k) => `${method} ${url}`.startsWith(k))
    const r = key ? all[key]! : { status: 404, body: { detail: 'not_found' } }
    const { status = 200, body } = typeof r === 'function' ? await r(call) : r
    return new Response(status === 204 || body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return { calls, fn, sent: (prefix: string) => calls.filter((c) => `${c.method} ${c.url}`.startsWith(prefix)) }
}

/** Fallos de axe (sin contraste: jsdom no calcula colores; los tokens tienen su propia prueba). */
export async function axeViolations(root: Element = document.body): Promise<string[]> {
  const r = await axe.run(root, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
}
