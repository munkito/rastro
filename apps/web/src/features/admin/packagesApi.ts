import { api } from '@/lib/api'

export interface PackageServer {
  id: string
  name: string
  kind: 'rastro' | 'trx'
  url: string
  enabled: boolean
  has_token: boolean
  transforms: number
}

/** Paquete (docs/api/F6.md §6). Los `builtin` llevan casi todo a `null`. */
export interface PackageInfo {
  id: string
  name: string
  version: string | null
  source: 'builtin' | 'upload' | 'url'
  url: string | null
  signer: string | null
  signed: boolean | null
  sha256: string | null
  bytes: number | null
  types: number
  type_ids: string[] | null
  terms_accepted: boolean | null
  disclaimer: string | null
  servers: PackageServer[]
  installed_at: string | null
  broken: string[] | string | null
}

export interface PackageList {
  packages: PackageInfo[]
  trusted_keys: number
  generation: number
}

export interface InstallFlags {
  accept_terms: boolean
  allow_unsigned: boolean
}

/** Términos que devuelve el 422 `terms_not_accepted`. */
export interface Terms {
  disclaimer: string | null
  sources: { id: string; license: string | null; docs_url: string | null }[]
}

export const listPackages = () => api<PackageList>('/admin/packages')

export function installUpload(file: File, sig: File | null, flags: InstallFlags) {
  const form = new FormData()
  form.set('file', file)
  if (sig) form.set('sig', sig)
  form.set('accept_terms', String(flags.accept_terms))
  form.set('allow_unsigned', String(flags.allow_unsigned))
  return api<PackageInfo>('/admin/packages', { method: 'POST', form })
}

export const installFromUrl = (url: string, sigUrl: string, flags: InstallFlags) =>
  api<PackageInfo>('/admin/packages/from-url', { method: 'POST', body: { url, ...(sigUrl ? { sig_url: sigUrl } : {}), ...flags } })

export const uninstallPackage = (id: string) => api<{ id: string }>(`/admin/packages/${encodeURIComponent(id)}`, { method: 'DELETE' })

export const PACKAGES_KEY = ['admin-packages']
