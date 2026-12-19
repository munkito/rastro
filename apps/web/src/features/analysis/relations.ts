/**
 * Selección por relación y camino más corto (F3a-01, F3a-02). Funciones puras sobre los enlaces.
 *
 * Dirección (docs/F3a-PLAN.md §1.5): en `forward` el origen es padre del destino; en `reverse`, al
 * revés; `both`, `none` y cualquier valor desconocido valen en los dos sentidos.
 */
export interface RelLink {
  id: string
  source_id: string
  target_id: string
  direction: string
}

type Step = { to: string; link: string }

export interface RelIndex {
  /** padre → hijos */
  down: Map<string, Step[]>
  /** hijo → padres */
  up: Map<string, Step[]>
  /** sin dirección */
  any: Map<string, Step[]>
}

const push = (m: Map<string, Step[]>, k: string, s: Step) => {
  const a = m.get(k)
  if (a) a.push(s)
  else m.set(k, [s])
}

export function buildIndex(links: Iterable<RelLink>): RelIndex {
  const idx: RelIndex = { down: new Map(), up: new Map(), any: new Map() }
  for (const l of links) {
    const { source_id: s, target_id: t, id } = l
    if (s === t) continue // una autoconexión no relaciona con nadie más
    push(idx.any, s, { to: t, link: id })
    push(idx.any, t, { to: s, link: id })
    const fwd = l.direction !== 'reverse'
    const rev = l.direction !== 'forward'
    if (fwd) {
      push(idx.down, s, { to: t, link: id })
      push(idx.up, t, { to: s, link: id })
    }
    if (rev) {
      push(idx.down, t, { to: s, link: id })
      push(idx.up, s, { to: t, link: id })
    }
  }
  return idx
}

function oneStep(m: Map<string, Step[]>, ids: Iterable<string>): Set<string> {
  const from = new Set(ids)
  const out = new Set<string>()
  for (const id of from) for (const s of m.get(id) ?? []) if (!from.has(s.to)) out.add(s.to)
  return out
}

export const parents = (idx: RelIndex, ids: Iterable<string>) => oneStep(idx.up, ids)
export const children = (idx: RelIndex, ids: Iterable<string>) => oneStep(idx.down, ids)

/** Entidades a 1..hops saltos (sin dirección), sin la selección. */
export function neighbors(idx: RelIndex, ids: Iterable<string>, hops: number): Set<string> {
  const seen = new Set(ids)
  const out = new Set<string>()
  let frontier = [...seen]
  for (let h = 0; h < hops && frontier.length; h++) {
    const next: string[] = []
    for (const id of frontier)
      for (const s of idx.any.get(id) ?? [])
        if (!seen.has(s.to)) {
          seen.add(s.to)
          out.add(s.to)
          next.push(s.to)
        }
    frontier = next
  }
  return out
}

/** Todas las entidades cuyo tipo coincide con el de alguna seleccionada (incluidas estas). */
export function sameType(typeOf: ReadonlyMap<string, string>, ids: Iterable<string>): Set<string> {
  const wanted = new Set<string>()
  for (const id of ids) {
    const t = typeOf.get(id)
    if (t !== undefined) wanted.add(t)
  }
  const out = new Set<string>()
  if (!wanted.size) return out
  for (const [id, t] of typeOf) if (wanted.has(t)) out.add(id)
  return out
}

export function invert(all: Iterable<string>, ids: Iterable<string>): Set<string> {
  const sel = new Set(ids)
  const out = new Set<string>()
  for (const id of all) if (!sel.has(id)) out.add(id)
  return out
}

export interface Path {
  nodes: string[]
  links: string[]
}

/** BFS de menos saltos. Sin camino, o si `from`/`to` no están en el grafo, null. */
export function shortestPath(idx: RelIndex, from: string, to: string, opts: { directed?: boolean } = {}): Path | null {
  if (from === to) return { nodes: [from], links: [] }
  const m = opts.directed ? idx.down : idx.any
  const prev = new Map<string, Step>()
  prev.set(from, { to: from, link: '' })
  let frontier = [from]
  while (frontier.length) {
    const next: string[] = []
    for (const id of frontier)
      for (const s of m.get(id) ?? []) {
        if (prev.has(s.to)) continue
        prev.set(s.to, { to: id, link: s.link })
        if (s.to === to) {
          const nodes = [to]
          const links: string[] = []
          for (let cur = to; cur !== from; ) {
            const p = prev.get(cur)!
            links.push(p.link)
            nodes.push(p.to)
            cur = p.to
          }
          return { nodes: nodes.reverse(), links: links.reverse() }
        }
        next.push(s.to)
      }
    frontier = next
  }
  return null
}
