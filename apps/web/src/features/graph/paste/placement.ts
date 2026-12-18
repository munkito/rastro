/**
 * Dónde cae un pegado: la rejilla se mueve como bloque (sin deformarse) hasta que ningún punto quede
 * a menos de `spacing / 2` de una entidad que ya estaba. Se busca el hueco más cercano al centro, en
 * anillos alrededor de él, para que el pegado quede a la vista; si no hay hueco cerca, el bloque va
 * debajo de todo el grafo, donde seguro que está libre. Quien pega mueve la cámara si hace falta.
 */
type Point = { x: number; y: number }

/** Anillos de búsqueda (de `spacing / 2` cada uno): unos 3.600 px alrededor del centro con la separación mínima. */
const MAX_RINGS = 60

export function avoidOverlap(grid: readonly Point[], existing: Iterable<Point>, spacing: number): Point[] {
  if (grid.length === 0) return []
  const r = spacing / 2
  const cells = new Map<number, Point[]>()
  const key = (cx: number, cy: number) => (cx + 2 ** 20) * 2 ** 21 + (cy + 2 ** 20)
  let maxY = -Infinity
  for (const p of existing) {
    if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue
    if (p.y > maxY) maxY = p.y
    const k = key(Math.floor(p.x / r), Math.floor(p.y / r))
    const bucket = cells.get(k)
    if (bucket) bucket.push(p)
    else cells.set(k, [p])
  }
  if (cells.size === 0) return grid.map((p) => ({ ...p }))
  const blocked = (x: number, y: number) => {
    const cx = Math.floor(x / r)
    const cy = Math.floor(y / r)
    for (let i = -1; i <= 1; i++)
      for (let j = -1; j <= 1; j++)
        for (const q of cells.get(key(cx + i, cy + j)) ?? []) if (Math.hypot(q.x - x, q.y - y) < r) return true
    return false
  }
  const free = (dx: number, dy: number) => grid.every((p) => !blocked(p.x + dx, p.y + dy))
  const shift = (dx: number, dy: number) => grid.map((p) => ({ x: p.x + dx, y: p.y + dy }))
  if (free(0, 0)) return shift(0, 0)
  for (let k = 1; k <= MAX_RINGS; k++) {
    // el anillo k: los desplazamientos con max(|i|, |j|) = k, del más corto al más largo
    const ring: [number, number][] = []
    for (let i = -k; i <= k; i++)
      for (let j = -k; j <= k; j++) if (Math.max(Math.abs(i), Math.abs(j)) === k) ring.push([i, j])
    ring.sort((a, b) => Math.hypot(a[0], a[1]) - Math.hypot(b[0], b[1]) || a[1] - b[1] || a[0] - b[0])
    for (const [i, j] of ring) if (free(i * r, j * r)) return shift(i * r, j * r)
  }
  // sin hueco cerca: debajo de la entidad más baja, con una fila de separación
  const top = Math.min(...grid.map((p) => p.y))
  return shift(0, maxY + spacing - top)
}
