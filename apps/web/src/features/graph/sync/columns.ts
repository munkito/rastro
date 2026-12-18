import type { Entity, GraphState, Link } from './types'

/** `GET /state?format=columns` (docs/api/F1.md §2): filas de valores y la lista de campos aparte. */
export interface ColumnsState {
  version: number
  format: 'columns'
  entity_fields: string[]
  entities: unknown[][]
  link_fields: string[]
  links: unknown[][]
}

/**
 * Filas a objetos. Los nombres salen de la respuesta, no de una lista fija: si el servidor añade un
 * campo, llega como en el formato de objetos. Una fila con otra longitud es un error del servidor.
 */
function toObjects<T>(fields: string[], rows: unknown[][], what: string): T[] {
  if (!Array.isArray(fields) || !Array.isArray(rows)) throw new Error(`/state: ${what} sin filas o sin campos`)
  const n = fields.length
  const out = new Array<T>(rows.length)
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i]!
    if (!Array.isArray(row) || row.length !== n) throw new Error(`/state: fila ${i} de ${what} con ${String(row?.length)} valores y ${n} campos`)
    const o: Record<string, unknown> = {}
    for (let j = 0; j < n; j++) o[fields[j]!] = row[j]
    out[i] = o as T
  }
  return out
}

export function fromColumns(s: ColumnsState): GraphState {
  if (s.format !== 'columns') throw new Error(`/state: formato inesperado ${String(s.format)}`)
  return {
    version: s.version,
    entities: toObjects<Entity>(s.entity_fields, s.entities, 'entities'),
    links: toObjects<Link>(s.link_fields, s.links, 'links'),
  }
}
