/**
 * Cómo se verá un grafo en pantalla al encuadrarlo (F3a-07). Las etiquetas de sigma miden siempre lo mismo en
 * píxeles; si el encuadre aleja la cámara, el sitio reservado en unidades del grafo se encoge y se pisan. Este
 * módulo calcula la escala del encuadre (la misma que usa el lienzo) para que los layouts reserven el sitio
 * que hará falta *a esa escala*, y lo comprueba.
 */

/** Margen del «ver todo»: el conjunto ocupa ≈ 87 % de la vista. */
export const FIT_MARGIN = 1.15
/** Inter 12 px: ≈ 7 px por carácter, con tope para valores muy largos. */
export const LABEL_CHAR_PX = 7
export const LABEL_MAX_CHARS = 48
export const LABEL_HEIGHT_PX = 16
/** Radio del icono a zoom 1 (`NODE_SIZE` de mirror.ts) y hueco hasta su etiqueta. */
export const ICON_RADIUS_PX = 12
export const LABEL_GAP_PX = 4
/** Aire alrededor de cada etiqueta en la rejilla del lienzo (`LABEL_PAD_PX` de graph/labelGrid.ts): se cuenta igual. */
export const LABEL_AIR_PX = 3

export interface View {
  width: number
  height: number
}
export interface Placed {
  x: number
  y: number
  label: string
  /** Factor de tamaño del icono («Ver por» con tamaño); 1 si no hay. */
  scale?: number
}

export const labelPx = (label: string) => Math.min(label.length, LABEL_MAX_CHARS) * LABEL_CHAR_PX
/** Radio del icono en pantalla a la escala `r` (sigma lo encoge con √r al alejar). */
export const iconPx = (r: number, scale = 1) => (ICON_RADIUS_PX * scale) / Math.sqrt(r)

/** La escala que elige el lienzo para un recuadro (unidades del grafo por píxel). */
export function ratioFor(width: number, height: number, view: View): number {
  const spread = Math.max(width / view.width, height / view.height)
  return spread === 0 ? 1 : Math.min(20, Math.max(0.05, spread * FIT_MARGIN, 0.25))
}

/**
 * Escala del encuadre de todo, contando la etiqueta a la derecha de cada icono. La etiqueta mide en unidades
 * `px × r`, y r depende de ella: se ajusta en dos pasadas (la segunda ya no cambia apenas).
 */
export function fitRatio(points: Iterable<Placed>, view: View): number {
  return fitBox(points, view).ratio
}

/** Escala y centro del encuadre de todo (el centro cuenta la etiqueta, que solo crece a la derecha). */
export function fitBox(points: Iterable<Placed>, view: View): { ratio: number; cx: number; cy: number } {
  const ps = [...points]
  if (!ps.length) return { ratio: 1, cx: 0, cy: 0 }
  let r = 1
  let box = { x0: 0, x1: 0, y0: 0, y1: 0 }
  for (let pass = 0; pass < 4; pass++) {
    box = { x0: Infinity, x1: -Infinity, y0: Infinity, y1: -Infinity }
    for (const p of ps) {
      const ic = iconPx(r, p.scale) * r
      box.x0 = Math.min(box.x0, p.x - ic)
      box.x1 = Math.max(box.x1, p.x + ic + (LABEL_GAP_PX + labelPx(p.label)) * r)
      box.y0 = Math.min(box.y0, p.y - Math.max(ic, (LABEL_HEIGHT_PX / 2) * r))
      box.y1 = Math.max(box.y1, p.y + Math.max(ic, (LABEL_HEIGHT_PX / 2) * r))
    }
    const next = ratioFor(box.x1 - box.x0, box.y1 - box.y0, view)
    if (Math.abs(next - r) < 0.005) {
      r = next
      break
    }
    r = next
  }
  return { ratio: r, cx: (box.x0 + box.x1) / 2, cy: (box.y0 + box.y1) / 2 }
}

export interface Movable extends Placed {
  pinned?: boolean
}

/** Aire alrededor de cada caja (icono + etiqueta) al separar, en píxeles de pantalla. */
const SEPARATION_PAD_PX = 7
/** Por encima, separar cuesta demasiado y a ese zoom apenas caben etiquetas: se deja como está. */
export const SEPARATE_MAX_NODES = 2000

/**
 * Separa los nodos para que, a la escala de su propio encuadre, ninguna etiqueta pise otra ni un icono
 * (F3a-07). Una disposición sin choques a la escala r tampoco los tiene a una escala menor (todo encoge en
 * unidades del grafo), así que basta con separar a la escala del encuadre y repetir si al separar crece.
 * Modifica `ps`; los fijados no se mueven.
 */
export function separateLabels(ps: Movable[], view: View, compact = false): void {
  if (ps.length < 2 || ps.length > SEPARATE_MAX_NODES) return
  // presupuesto de trabajo (nodos × pasadas), no de tiempo: mismo resultado en cualquier máquina
  const budget = { left: SEPARATE_WORK }
  // de todo lo probado se queda lo que deja leer más etiquetas sin alejarse más del tope
  const best: { at: { x: number; y: number }[] | null; clashes: number; r: number } = { at: null, clashes: Infinity, r: Infinity }
  const consider = () => {
    const r = fitRatio(ps, view)
    const clashes = r <= MAX_FIT_RATIO ? labelClashes(ps, r) : Infinity
    if (!best.at || clashes < best.clashes || (clashes === best.clashes && r < best.r))
      Object.assign(best, { at: ps.map((p) => ({ x: p.x, y: p.y })), clashes, r })
    return clashes
  }
  const restoreBest = () => {
    const at = best.at
    if (at) ps.forEach((p, i) => Object.assign(p, at[i]))
  }
  if (compact) compactToView(ps, view, 1)
  if (consider() === 0) return
  let r = Math.max(fitRatio(ps, view), 0.25)
  // empaquetar: separar a la escala del encuadre y, si al separar se sale del lienzo, encoger y repetir
  for (let round = 0; round < (compact ? 30 : 0) && budget.left > 0; round++) {
    removeOverlaps(ps, r, budget)
    if (consider() === 0) return
    const next = fitRatio(ps, view)
    // se encoge a medias (raíz del exceso): encoger del todo deshace la separación y no converge
    if (next > r) scaleAround(ps, Math.sqrt(r / next))
    else r = next
  }
  // lo que no se pueda empaquetar se abre lo justo: se prueba a separar para escalas crecientes, desde lo
  // mejor visto, y vale la primera cuyo encuadre no pide más; hasta un tope, porque más lejos el icono es
  // un punto. Las que no quepan aparecen al acercar. Agotado el presupuesto, lo mejor hasta entonces.
  const from = best.at ?? ps.map((p) => ({ x: p.x, y: p.y }))
  for (
    let target = Math.max(r, fitRatio(ps, view)) * 1.1;
    target <= MAX_FIT_RATIO * 1.0001 && budget.left > 0;
    target = Math.min(target * 1.15, MAX_FIT_RATIO + (target >= MAX_FIT_RATIO ? 1 : 0))
  ) {
    ps.forEach((p, i) => Object.assign(p, from[i]))
    removeOverlaps(ps, target, budget)
    if (consider() === 0) return
  }
  restoreBest()
}

/** Trabajo máximo de la separación, en nodos × pasadas (≈ 1 s con 2.000 nodos en el worker). */
export const SEPARATE_WORK = 3_000_000

/** Escala de encuadre máxima que buscan las distribuciones (a 4, el icono de 12 px baja de 6 y sigma quita la etiqueta). */
export const MAX_FIT_RATIO = 3.5

/**
 * Las distribuciones de fuerzas salen a una escala arbitraria: se encogen (nunca se agrandan) para que los
 * centros quepan en el lienzo a zoom 1, y la separación abre después solo lo necesario. Los fijados no se mueven.
 */
function scaleAround(ps: Movable[], k: number): void {
  const free = ps.filter((p) => !p.pinned)
  if (free.length < ps.length || !free.length) return
  const cx = free.reduce((a, p) => a + p.x, 0) / free.length
  const cy = free.reduce((a, p) => a + p.y, 0) / free.length
  for (const p of free) {
    p.x = cx + (p.x - cx) * k
    p.y = cy + (p.y - cy) * k
  }
}

function compactToView(ps: Movable[], view: View, r: number): void {
  const free = ps.filter((p) => !p.pinned)
  if (free.length < 2 || free.length < ps.length) return
  const xs = free.map((p) => p.x)
  const ys = free.map((p) => p.y)
  const w = Math.max(...xs) - Math.min(...xs)
  const h = Math.max(...ys) - Math.min(...ys)
  const maxLabel = Math.max(...free.map((p) => labelPx(p.label) + ICON_RADIUS_PX * 2 * (p.scale ?? 1)))
  const s = Math.min(
    w > 0 ? (Math.max(view.width / FIT_MARGIN - maxLabel, 1) * r) / w : Infinity,
    h > 0 ? ((view.height / FIT_MARGIN - LABEL_HEIGHT_PX) * r) / h : Infinity,
  )
  if (!(s < 1)) return
  const cx = xs.reduce((a, b) => a + b, 0) / free.length
  const cy = ys.reduce((a, b) => a + b, 0) / free.length
  for (const p of free) {
    p.x = cx + (p.x - cx) * s
    p.y = cy + (p.y - cy) * s
  }
}

/** Clave numérica de celda (más barata que un texto); vale para ±2^20 celdas por eje. */
const cellId = (bx: number, by: number) => (bx + 1048576) * 2097152 + (by + 1048576)

export function removeOverlaps(ps: Movable[], r: number, budget = { left: Infinity }): void {
  const pad = SEPARATION_PAD_PX * r
  const ics = ps.map((p) => iconPx(r, p.scale) * r)
  const halves = ics.map((ic) => Math.max(ic, (LABEL_HEIGHT_PX / 2) * r) + pad / 2)
  const lefts = ics.map((ic) => ic + pad / 2)
  const rights = ps.map((p, i) => ics[i]! + (LABEL_GAP_PX + labelPx(p.label)) * r + pad / 2)
  const B = Math.max(...rights) + Math.max(...lefts)
  for (let it = 0; it < 500 && budget.left > 0; it++) {
    budget.left -= ps.length
    const grid = new Map<number, number[]>()
    ps.forEach((p, i) => {
      for (let bx = Math.floor((p.x - lefts[i]!) / B); bx <= Math.floor((p.x + rights[i]!) / B); bx++) {
        const k = cellId(bx, Math.floor(p.y / B))
        const l = grid.get(k)
        if (l) l.push(i)
        else grid.set(k, [i])
      }
    })
    let moved = false
    const seen = new Set<number>()
    for (let i = 0; i < ps.length; i++) {
      const a = ps[i]!
      for (let bx = Math.floor((a.x - lefts[i]!) / B); bx <= Math.floor((a.x + rights[i]!) / B); bx++)
        for (let by = Math.floor(a.y / B) - 1; by <= Math.floor(a.y / B) + 1; by++)
          for (const j of grid.get(cellId(bx, by)) ?? []) {
            if (j <= i || seen.has(i * ps.length + j)) continue
            seen.add(i * ps.length + j)
            const b = ps[j]!
            const ox = Math.min(a.x + rights[i]!, b.x + rights[j]!) - Math.max(a.x - lefts[i]!, b.x - lefts[j]!)
            const oy = halves[i]! + halves[j]! - Math.abs(a.y - b.y)
            // un poco más de lo justo: sin ello, tres que se empujan entre sí pueden no acabar nunca
            const kick = 1.1
            if (ox <= 0 || oy <= 0 || (a.pinned && b.pinned)) continue
            moved = true
            // se separan por el eje que menos hay que mover; a partes iguales salvo si uno está fijado
            const wa = a.pinned ? 0 : b.pinned ? 1 : 0.5
            const wb = 1 - wa
            if (oy <= ox) {
              const s = a.y < b.y || (a.y === b.y && i < j) ? -1 : 1
              a.y += s * oy * wa * kick
              b.y -= s * oy * wb * kick
            } else {
              const ca = a.x + (rights[i]! - lefts[i]!) / 2
              const cb = b.x + (rights[j]! - lefts[j]!) / 2
              const s = ca < cb || (ca === cb && i < j) ? -1 : 1
              a.x += s * ox * wa * kick
              b.x -= s * ox * wb * kick
            }
          }
      seen.clear()
    }
    if (!moved) return
  }
}

interface Rect {
  x0: number
  x1: number
  y0: number
  y1: number
  owner: number
}

/**
 * Cuántas etiquetas se pisan con otra etiqueta o con el icono de otro nodo, vistas en pantalla a la escala `r`.
 * Rejilla por cubetas: lineal en la práctica.
 */
export function labelClashes(points: Placed[], r: number): number {
  const B = 64
  const grid = new Map<string, Rect[]>()
  const rects: Rect[] = []
  points.forEach((p, i) => {
    const ic = iconPx(r, p.scale)
    const sx = p.x / r
    const sy = -p.y / r
    rects.push({
      x0: sx - ic,
      x1: sx + ic,
      y0: sy - ic,
      y1: sy + ic,
      owner: i,
    })
    // con el aire de la rejilla: si aquí no chocan pero allí sí, el lienzo quita la etiqueta
    const lx = sx + ic + LABEL_GAP_PX
    rects.push({
      x0: lx,
      x1: lx + labelPx(p.label) + LABEL_AIR_PX,
      y0: sy - LABEL_HEIGHT_PX / 2 - LABEL_AIR_PX,
      y1: sy + LABEL_HEIGHT_PX / 2 + LABEL_AIR_PX,
      owner: -1 - i,
    })
  })
  for (const q of rects)
    for (let bx = Math.floor(q.x0 / B); bx <= Math.floor(q.x1 / B); bx++)
      for (let by = Math.floor(q.y0 / B); by <= Math.floor(q.y1 / B); by++) {
        const k = `${bx},${by}`
        const l = grid.get(k)
        if (l) l.push(q)
        else grid.set(k, [q])
      }
  let clashes = 0
  for (const a of rects) {
    if (a.owner >= 0) continue // solo se cuentan etiquetas
    const me = -1 - a.owner
    let hit = false
    for (let bx = Math.floor(a.x0 / B); bx <= Math.floor(a.x1 / B) && !hit; bx++)
      for (let by = Math.floor(a.y0 / B); by <= Math.floor(a.y1 / B) && !hit; by++)
        for (const b of grid.get(`${bx},${by}`) ?? []) {
          const other = b.owner >= 0 ? b.owner : -1 - b.owner
          if (other === me) continue
          if (a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1) {
            hit = true
            break
          }
        }
    if (hit) clashes++
  }
  return clashes
}
