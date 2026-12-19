/**
 * Colecciones (F3b-B5, ADR 0008): las entidades del mismo tipo con exactamente los mismos vecinos (y en el mismo
 * sentido) se agrupan en una, si son al menos `threshold`. Es una vista: no cambia el grafo ni crea operaciones.
 * Función pura, sin dependencias del lienzo.
 */
export interface CollectionInput {
  nodes: { id: string; type: string }[]
  edges: { source: string; target: string }[]
}
export interface CollectionOptions {
  /** Tamaño mínimo del grupo (5 a 500; 25 por defecto). */
  threshold: number
  /** Fijadas, seleccionadas y ocultas: nunca se agrupan. */
  exclude: ReadonlySet<string>
  /** Claves de colecciones que el usuario desagrupó a mano: no se vuelven a formar. */
  ungrouped: ReadonlySet<string>
}
export interface Collection {
  /** Estable: depende del tipo y del vecindario, no del orden ni de los miembros. */
  key: string
  type: string
  /** Ordenados por id. */
  members: string[]
  /** Un enlace agregado por vecino: cuántos enlaces salen de los miembros hacia él (`out`) y llegan de él (`in`). */
  neighbors: { id: string; out: number; in: number }[]
}

export const DEFAULT_THRESHOLD = 25

/** FNV-1a de 32 bits en hexadecimal: corto para guardarlo en las preferencias (lista de desagrupadas). */
function hash(s: string): string {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return (h >>> 0).toString(16).padStart(8, '0')
}

export function computeCollections(input: CollectionInput, opts: CollectionOptions): Collection[] {
  const type = new Map(input.nodes.map((n) => [n.id, n.type]))
  // vecindario de cada entidad: «o:id» (sale hacia id) e «i:id» (llega de id), sin repetidos ni bucles
  const nb = new Map<string, Set<string>>()
  const add = (a: string, tag: string) => {
    let s = nb.get(a)
    if (!s) nb.set(a, (s = new Set()))
    s.add(tag)
  }
  for (const e of input.edges) {
    if (e.source === e.target || !type.has(e.source) || !type.has(e.target)) continue
    add(e.source, `o:${e.target}`)
    add(e.target, `i:${e.source}`)
  }
  // firma = tipo + vecindario ordenado (cada lista es la de una entidad: corta en los grupos que interesan)
  const groups = new Map<string, string[]>()
  for (const [id, t] of type) {
    if (opts.exclude.has(id)) continue
    const s = nb.get(id)
    if (!s || s.size === 0) continue
    const sig = `${t}\n${[...s].sort().join('\n')}`
    const g = groups.get(sig)
    if (g) g.push(id)
    else groups.set(sig, [id])
  }
  const out: Collection[] = []
  for (const [sig, members] of groups) {
    if (members.length < opts.threshold) continue
    const key = `col:${hash(sig)}`
    if (opts.ungrouped.has(key)) continue
    const t = sig.slice(0, sig.indexOf('\n'))
    const tags = sig.slice(t.length + 1).split('\n')
    const byId = new Map<string, { id: string; out: number; in: number }>()
    for (const tag of tags) {
      const id = tag.slice(2)
      const n = byId.get(id) ?? { id, out: 0, in: 0 }
      if (tag[0] === 'o') n.out = members.length
      else n.in = members.length
      byId.set(id, n)
    }
    out.push({
      key,
      type: t,
      members: members.sort(),
      neighbors: [...byId.values()].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)),
    })
  }
  return out.sort((a, b) => (a.key < b.key ? -1 : 1))
}
