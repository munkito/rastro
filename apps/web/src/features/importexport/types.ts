/** Contrato de docs/api/F4a.md. */

export type ImportStatus = 'awaiting_mapping' | 'queued' | 'running' | 'done' | 'error' | 'cancelled'

export interface SkippedRow {
  row: number | null
  /** En español; la web lo traduce cuando trae `code` (y el tipo y el valor). */
  reason: string
  code?: 'invalid_value'
  type_id?: string
  value?: string
}

export interface ImportSummary {
  entities_created?: number
  entities_merged?: number
  links_created?: number
  links_merged?: number
  skipped_count?: number
  skipped?: SkippedRow[]
  warnings?: string[]
  evidences_kept?: number
  evidences_dropped?: number
}

export interface ImportJob {
  id: string
  graph_id: string
  format: string
  filename: string
  size: number
  status: ImportStatus
  progress: number
  summary: ImportSummary
  error: string | null
  seq_from: number | null
  seq_to: number | null
  created_at: string
}

export interface ImportPreview {
  columns: string[]
  rows: string[][]
  sheets: string[]
  sheet: string | null
  total_rows: number | null
  types_found: Record<string, number>
  suggested: { types?: Record<string, string> }
}

export interface UploadResult {
  import: ImportJob
  preview: ImportPreview | null
}

/** Mapeo de una tabla (`core.table`). */
export interface TableMapping {
  header: boolean
  sheet?: string
  columns: (
    | { index: number; role: 'entity'; type_id: string }
    | { index: number; role: 'property'; of: number; name: string }
    | { index: number; role: 'ignore' }
  )[]
  links: { source: number; target: number; label: string }[]
}

export interface MtgxMapping {
  types: Record<string, string>
}

export interface ImportTemplate {
  id: string
  name: string
  columns: string[]
  mapping: TableMapping
  updated_at: string
}

export const isTerminal = (s: ImportStatus) => s === 'done' || s === 'error' || s === 'cancelled'

export const EXPORT_FORMATS = ['core.rastro', 'core.graphml', 'core.csv'] as const
export type ExportFormat = (typeof EXPORT_FORMATS)[number]
export const IMPORT_ACCEPT = '.rastro,.graphml,.csv,.tsv,.txt,.xlsx,.mtgx,.zip'
