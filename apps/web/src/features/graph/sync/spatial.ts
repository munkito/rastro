export interface Pt {
  x: number
  y: number
}

/** Cuadrícula uniforme: consultas por rectángulo o polígono sin recorrer todos los nodos. */
export class SpatialGrid {
  private readonly cells = new Map<number, { id: string; x: number; y: number }[]>()
  private readonly cell: number
  private readonly minX: number
  private readonly minY: number
  private readonly cols: number
  private readonly rows: number

  constructor(points: Iterable<{ id: string; x: number; y: number }>) {
    const list = [...points]
    let minX = Infinity
    let minY = Infinity
    let maxX = -Infinity
    let maxY = -Infinity
    for (const p of list) {
      minX = Math.min(minX, p.x)
      minY = Math.min(minY, p.y)
      maxX = Math.max(maxX, p.x)
      maxY = Math.max(maxY, p.y)
    }
    if (!list.length) {
      minX = minY = maxX = maxY = 0
    }
    const w = Math.max(maxX - minX, 1e-9)
    const h = Math.max(maxY - minY, 1e-9)
    // ~2 puntos por celda de media, con un máximo de 2.048 celdas por lado
    this.cell = Math.max(Math.sqrt((w * h * 2) / Math.max(list.length, 1)), Math.max(w, h) / 2048, 1e-9)
    this.minX = minX
    this.minY = minY
    this.cols = Math.floor(w / this.cell) + 1
    this.rows = Math.floor(h / this.cell) + 1
    for (const p of list) {
      const k = this.key(this.cx(p.x), this.cy(p.y))
      const c = this.cells.get(k)
      if (c) c.push(p)
      else this.cells.set(k, [p])
    }
  }

  private cx(x: number): number {
    return Math.floor((x - this.minX) / this.cell)
  }
  private cy(y: number): number {
    return Math.floor((y - this.minY) / this.cell)
  }
  private key(cx: number, cy: number): number {
    return cy * (this.cols + 1) + cx
  }

  queryRect(x0: number, y0: number, x1: number, y1: number): string[] {
    const [lx, hx] = [Math.min(x0, x1), Math.max(x0, x1)]
    const [ly, hy] = [Math.min(y0, y1), Math.max(y0, y1)]
    const out: string[] = []
    const c0 = Math.max(this.cx(lx), 0)
    const c1 = Math.min(this.cx(hx), this.cols - 1)
    const r0 = Math.max(this.cy(ly), 0)
    const r1 = Math.min(this.cy(hy), this.rows - 1)
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        for (const p of this.cells.get(this.key(c, r)) ?? []) {
          if (p.x >= lx && p.x <= hx && p.y >= ly && p.y <= hy) out.push(p.id)
        }
      }
    }
    return out
  }

  queryPolygon(poly: Pt[]): string[] {
    if (poly.length < 3) return []
    const xs = poly.map((p) => p.x)
    const ys = poly.map((p) => p.y)
    const poss = this.queryRect(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys))
    const pos = new Map<string, Pt>()
    for (const c of this.cells.values()) for (const p of c) pos.set(p.id, p)
    return poss.filter((id) => pointInPolygon(pos.get(id)!, poly))
  }
}

export function pointInPolygon(p: Pt, poly: Pt[]): boolean {
  let inside = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i]!
    const b = poly[j]!
    if (a.y > p.y !== b.y > p.y && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) inside = !inside
  }
  return inside
}
