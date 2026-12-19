import { api } from '@/lib/api'

/** Un resultado de `GET /api/search` (docs/api/F3b.md). */
export interface SearchHit {
  case_id: string
  case_name: string
  graph_id: string
  graph_name: string
  entity_id: string
  type_id: string
  value: string
  score: number
}
export interface SearchResult {
  results: SearchHit[]
  truncated: boolean
}

export const QUERY_MIN = 3
export const QUERY_MAX = 200

export function searchAll(q: string): Promise<SearchResult> {
  return api<SearchResult>(`/search?q=${encodeURIComponent(q)}`)
}

/** Agrupa por caso y grafo, conservando el orden de relevancia del servidor. */
export function groupHits(hits: SearchHit[]): { key: string; case_id: string; case_name: string; graph_id: string; graph_name: string; hits: SearchHit[] }[] {
  const out = new Map<string, { key: string; case_id: string; case_name: string; graph_id: string; graph_name: string; hits: SearchHit[] }>()
  for (const h of hits) {
    const key = `${h.case_id}/${h.graph_id}`
    let g = out.get(key)
    if (!g) out.set(key, (g = { key, case_id: h.case_id, case_name: h.case_name, graph_id: h.graph_id, graph_name: h.graph_name, hits: [] }))
    g.hits.push(h)
  }
  return [...out.values()]
}
