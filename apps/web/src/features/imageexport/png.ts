import { arrowHead, IMAGE_THEMES, labelPlate, LEGEND_LAYOUT, type Scene } from './scene'
import { safeColor, safeIcon } from './svg'

function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
}

/** Pinta la escena en un lienzo aparte (no el de sigma: no hay tope de textura WebGL) y la da como PNG. */
export async function sceneToPng(s: Scene): Promise<Blob> {
  const t = IMAGE_THEMES[s.theme]
  const canvas = document.createElement('canvas')
  canvas.width = s.width
  canvas.height = s.height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('no_canvas')
  ctx.fillStyle = t.background
  ctx.fillRect(0, 0, s.width, s.height)
  for (const e of s.edges) {
    const c = safeColor(e.color, '#9ca3af')
    ctx.strokeStyle = c
    ctx.fillStyle = c
    ctx.lineWidth = e.width
    ctx.beginPath()
    ctx.moveTo(e.x1, e.y1)
    ctx.lineTo(e.x2, e.y2)
    ctx.stroke()
    const tips: [number, number, number, number, number][] = []
    if (e.head) tips.push([e.x1, e.y1, e.x2, e.y2, e.r2])
    if (e.tail) tips.push([e.x2, e.y2, e.x1, e.y1, e.r1])
    for (const [fx, fy, tx, ty, r] of tips) {
      const [a, b, d] = arrowHead(fx, fy, tx, ty, r, e.width, s.k)
      ctx.beginPath()
      ctx.moveTo(...a!)
      ctx.lineTo(...b!)
      ctx.lineTo(...d!)
      ctx.closePath()
      ctx.fill()
    }
  }
  const icons = new Map<string, HTMLImageElement | null>()
  for (const src of [...s.nodes.map((n) => n.icon), ...s.legend.map((l) => l.icon ?? '')].map(safeIcon)) {
    if (src && !icons.has(src)) icons.set(src, null)
  }
  await Promise.all([...icons.keys()].map(async (src) => icons.set(src, await loadImage(src))))
  for (const n of s.nodes) {
    ctx.globalAlpha = n.opacity
    if (n.ring) {
      ctx.strokeStyle = safeColor(n.ring)
      ctx.lineWidth = 3 * s.k
      ctx.beginPath()
      ctx.arc(n.x, n.y, n.r + 3 * s.k, 0, Math.PI * 2)
      ctx.stroke()
    }
    ctx.fillStyle = safeColor(n.color)
    ctx.beginPath()
    ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2)
    ctx.fill()
    const img = icons.get(safeIcon(n.icon))
    if (img) {
      const side = n.r * 2 * 0.64
      ctx.drawImage(img, n.x - side / 2, n.y - side / 2, side, side)
    }
  }
  ctx.globalAlpha = 1
  ctx.font = `${s.fontSize}px Inter, "DejaVu Sans", sans-serif`
  ctx.textBaseline = 'middle'
  ctx.lineJoin = 'round'
  ctx.lineWidth = 3 * s.k
  ctx.strokeStyle = t.halo
  ctx.fillStyle = t.label
  for (const n of s.nodes) {
    if (!n.label) continue
    const x = n.x + n.r + 4 * s.k
    const p = labelPlate(n, s.k, ctx.measureText(n.label).width)
    ctx.fillStyle = t.background
    ctx.beginPath()
    ctx.roundRect(p.x, p.y, p.w, p.h, 3 * s.k)
    ctx.fill()
    ctx.fillStyle = t.label
    ctx.strokeText(n.label, x, n.y)
    ctx.fillText(n.label, x, n.y)
  }
  if (s.legend.length) {
    const { pad, row } = LEGEND_LAYOUT
    s.legend.forEach((l, i) => {
      const y = s.legendY + (pad / 2 + row * i + row / 2) * s.k
      ctx.fillStyle = safeColor(l.color)
      ctx.beginPath()
      ctx.arc((pad + 6) * s.k, y, 7 * s.k, 0, Math.PI * 2)
      ctx.fill()
      const img = icons.get(safeIcon(l.icon ?? ''))
      if (img) ctx.drawImage(img, (pad + 1.5) * s.k, y - 4.5 * s.k, 9 * s.k, 9 * s.k)
      ctx.fillStyle = t.legend
      ctx.fillText(l.label, (pad + 18) * s.k, y)
    })
    if (s.legendMore > 0) {
      ctx.fillText(`+${s.legendMore}`, (pad + 18) * s.k, s.legendY + (pad / 2 + row * s.legend.length + row / 2) * s.k)
    }
  }
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('no_png'))), 'image/png'))
}
