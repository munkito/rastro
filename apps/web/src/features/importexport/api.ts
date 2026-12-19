import { ApiError, api, apiRaw } from '@/lib/api'
import type { CommittedOp } from '../graph/sync/types'
import type { ExportFormat, ImportJob, ImportPreview, ImportTemplate, TableMapping, MtgxMapping, UploadResult } from './types'

export const uploadImport = (graphId: string, file: File) =>
  api<UploadResult>(`/graphs/${graphId}/imports`, { method: 'POST', raw: file, query: { filename: file.name } })

export const previewSheet = (importId: string, sheet: string) =>
  api<{ import: ImportJob; preview: ImportPreview }>(`/imports/${importId}/preview`, { method: 'POST', query: { sheet } })

export const startImport = (importId: string, mapping: TableMapping | MtgxMapping) =>
  api<unknown>(`/imports/${importId}/start`, { method: 'POST', body: { mapping } })

export const cancelImport = (importId: string) => api<unknown>(`/imports/${importId}/cancel`, { method: 'POST' })
export const getImport = (importId: string) => api<ImportJob>(`/imports/${importId}`)

export const listTemplates = () => api<ImportTemplate[]>('/import-templates')
export const saveTemplate = (body: { name: string; columns: string[]; mapping: TableMapping }) =>
  api<ImportTemplate>('/import-templates', { method: 'PUT', body })
export const deleteTemplate = (id: string) => api(`/import-templates/${id}`, { method: 'DELETE' })

/** Nombre del fichero de `Content-Disposition` (ASCII) o, si falta, uno por defecto. */
export function filenameOf(res: Response, fallback: string): string {
  const m = /filename="?([^";]+)"?/i.exec(res.headers.get('Content-Disposition') ?? '')
  return m?.[1]?.trim() || fallback
}

export async function fetchExport(graphId: string, format: ExportFormat, evidences: boolean) {
  const res = await apiRaw(`/graphs/${graphId}/export`, { query: { format, evidences: evidences ? 1 : 0 } })
  return { blob: await res.blob(), filename: filenameOf(res, `graph.${format.replace('core.', '')}`) }
}

/** Entrega el fichero al navegador como una descarga. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.rel = 'noopener'
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

const PAGE = 1000

/** Operaciones con `from <= seq <= to`, paginando de `PAGE` en `PAGE` y parando en `to`. */
export async function fetchOpsRange(graphId: string, from: number, to: number): Promise<CommittedOp[]> {
  const out: CommittedOp[] = []
  let since = from - 1
  for (;;) {
    const page = await api<{ version: number; ops: CommittedOp[] }>(`/graphs/${graphId}/ops`, { query: { since, limit: PAGE } })
    for (const op of page.ops) if (op.seq >= from && op.seq <= to) out.push(op)
    const last = page.ops[page.ops.length - 1]
    if (!last || last.seq >= to || page.ops.length < PAGE || page.version <= since) return out
    since = page.version
  }
}

/** Texto de un error de importación: el `info` de la API manda; si falta, uno por estado. */
export function infoOf(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null
  const info = (e.data as { info?: unknown } | undefined)?.info
  return typeof info === 'string' && info.trim() ? info : null
}
