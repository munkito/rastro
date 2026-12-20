import { api } from '@/lib/api'

export type ServerKind = 'rastro' | 'trx'

/** Transform del manifiesto aceptado (solo lo que la interfaz muestra o reedita). */
export interface ManifestTransform {
  id: string
  display_name?: string
  trx_name?: string
  [k: string]: unknown
}

/** Servidor remoto (docs/api/F6.md §1). El token nunca llega: solo `has_token`. */
export interface RemoteServer {
  id: string
  name: string
  kind: ServerKind
  url: string
  enabled: boolean
  has_token: boolean
  manifest: { protocol?: string; server?: { name?: string; version?: string }; transforms?: ManifestTransform[] } | null
  transforms: string[]
  manifest_read_at: string | null
  manifest_error: string | null
  created_at: string
  package?: string | null
}

export interface CreateServer {
  name: string
  kind: ServerKind
  url: string
  token?: string
}
export interface PatchServer {
  url?: string
  token?: string
  enabled?: boolean
}

export interface ManifestRead extends RemoteServer {
  warnings: string[]
}
export interface TestResult {
  ok: boolean
  status: number | null
  error: string | null
  transforms: number
  warnings?: string[]
}

const base = '/admin/remote-servers'
const one = (id: string) => `${base}/${encodeURIComponent(id)}`

export const listServers = () => api<RemoteServer[]>(base)
export const createServer = (body: CreateServer) => api<RemoteServer>(base, { method: 'POST', body })
export const patchServer = (id: string, body: PatchServer) => api<RemoteServer>(one(id), { method: 'PATCH', body })
export const deleteServer = (id: string) => api(one(id), { method: 'DELETE' })
export const readManifest = (id: string) => api<ManifestRead>(`${one(id)}/manifest`, { method: 'POST' })
export const testServer = (id: string) => api<TestResult>(`${one(id)}/test`, { method: 'POST' })
export const setTrxTransforms = (id: string, transforms: unknown[]) =>
  api<RemoteServer>(`${one(id)}/transforms`, { method: 'PUT', body: { transforms } })

export const SERVERS_KEY = ['admin-remote-servers']
