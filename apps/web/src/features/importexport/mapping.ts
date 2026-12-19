import type { ImportTemplate, MtgxMapping, TableMapping } from './types'

export type ColumnRole = 'ignore' | 'entity' | 'property'

export interface ColumnDraft {
  role: ColumnRole
  typeId: string
  /** Para una propiedad, la columna-entidad a la que pertenece. */
  of: number | null
  name: string
}

export interface LinkDraft {
  source: number | null
  target: number | null
  label: string
}

export interface TableDraft {
  header: boolean
  columns: ColumnDraft[]
  links: LinkDraft[]
}

export const emptyColumn = (): ColumnDraft => ({ role: 'ignore', typeId: '', of: null, name: '' })
export const emptyDraft = (width: number, header = true): TableDraft => ({
  header,
  columns: Array.from({ length: width }, emptyColumn),
  links: [],
})

export type IssueCode =
  | 'no_entity'
  | 'type_missing'
  | 'property_no_owner'
  | 'property_owner_invalid'
  | 'property_name'
  | 'link_incomplete'
  | 'link_same'
  | 'link_not_entity'

export interface DraftIssue {
  code: IssueCode
  /** Columna afectada (índice) o enlace afectado (posición en la lista). */
  column?: number
  link?: number
}

/** Lo que el servidor rechazaría, detectado antes de enviar. */
export function validateDraft(d: TableDraft): DraftIssue[] {
  const issues: DraftIssue[] = []
  const isEntity = (i: number | null) => i !== null && d.columns[i]?.role === 'entity'
  if (!d.columns.some((c) => c.role === 'entity')) issues.push({ code: 'no_entity' })
  d.columns.forEach((c, i) => {
    if (c.role === 'entity' && !c.typeId) issues.push({ code: 'type_missing', column: i })
    if (c.role === 'property') {
      if (c.of === null) issues.push({ code: 'property_no_owner', column: i })
      else if (!isEntity(c.of)) issues.push({ code: 'property_owner_invalid', column: i })
      if (!c.name.trim()) issues.push({ code: 'property_name', column: i })
    }
  })
  d.links.forEach((l, i) => {
    if (l.source === null || l.target === null) issues.push({ code: 'link_incomplete', link: i })
    else if (l.source === l.target) issues.push({ code: 'link_same', link: i })
    else if (!isEntity(l.source) || !isEntity(l.target)) issues.push({ code: 'link_not_entity', link: i })
  })
  return issues
}

/** El cuerpo de `start` para una tabla. Presupone un borrador válido. */
export function buildTableMapping(d: TableDraft, sheet?: string | null): TableMapping {
  const columns: TableMapping['columns'] = d.columns.map((c, index) => {
    if (c.role === 'entity') return { index, role: 'entity', type_id: c.typeId }
    if (c.role === 'property') return { index, role: 'property', of: c.of ?? -1, name: c.name.trim() }
    return { index, role: 'ignore' }
  })
  const links = d.links.flatMap((l) =>
    l.source === null || l.target === null ? [] : [{ source: l.source, target: l.target, label: l.label.trim() }],
  )
  return { header: d.header, ...(sheet ? { sheet } : {}), columns, links }
}

/** Borrador a partir de un mapeo guardado; lo que no cabe en `width` columnas se descarta. */
export function draftFromMapping(m: TableMapping, width: number): TableDraft {
  const d = emptyDraft(width, m.header)
  for (const c of m.columns) {
    if (c.index < 0 || c.index >= width) continue
    if (c.role === 'entity') d.columns[c.index] = { role: 'entity', typeId: c.type_id, of: null, name: '' }
    else if (c.role === 'property') d.columns[c.index] = { role: 'property', typeId: '', of: c.of, name: c.name }
  }
  d.links = m.links.filter((l) => l.source < width && l.target < width).map((l) => ({ ...l }))
  return d
}

const sameColumns = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i])

/** La plantilla cuyas columnas son exactamente estas, la guardada más recientemente si hay varias. */
export function findTemplate(templates: ImportTemplate[], columns: string[]): ImportTemplate | undefined {
  return templates.filter((t) => sameColumns(t.columns, columns)).sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0]
}

export const UNKNOWN_TYPE = 'rastro.Unknown'

/** Equivalencias de un `.mtgx`: lo propuesto por la API, con lo editado encima. */
export function initialTypeMap(found: Record<string, number>, suggested: Record<string, string> | undefined): Record<string, string> {
  return Object.fromEntries(Object.keys(found).map((t) => [t, suggested?.[t] ?? UNKNOWN_TYPE]))
}

export const buildMtgxMapping = (types: Record<string, string>): MtgxMapping => ({ types: { ...types } })

/** Nombre de un fichero sin su extensión, para llamar así al grafo nuevo. */
export function graphNameOf(filename: string): string {
  const base = filename.replace(/^.*[\\/]/, '')
  const dot = base.lastIndexOf('.')
  const name = (dot > 0 ? base.slice(0, dot) : base).trim()
  return (name || base || 'Import').slice(0, 120)
}
