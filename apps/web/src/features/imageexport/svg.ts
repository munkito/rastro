import { arrowHead, IMAGE_THEMES, labelPlate, LEGEND_LAYOUT, type Scene } from './scene'

/** Fuera lo que el XML 1.0 no admite (controles, U+FFFE/FFFF y sustitutos sueltos). */
// eslint-disable-next-line no-control-regex
const BAD_XML = /[\u0000-\u0008\u000b\u000c\u000e-\u001f￾￿]|[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g

export function esc(s: string): string {
  return s
    .replace(BAD_XML, '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')
}

const COLOR = /^(#[0-9a-f]{3,8}|rgba?\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*(,\s*[\d.]+\s*)?\))$/i
/** Solo un color de verdad llega a un atributo; si no, el gris de «tipo desconocido». */
export const safeColor = (c: string | undefined, fallback = '#7d8796') => (c && COLOR.test(c.trim()) ? c.trim() : fallback)
/** Solo iconos en línea (los del catálogo): ni red ni `javascript:`. */
export const safeIcon = (src: string) => (/^data:image\/(svg\+xml|png)[;,]/i.test(src) ? src : '')

const n2 = (v: number) => (Math.round(v * 100) / 100).toString()

/** La escena como SVG autónomo (sin referencias externas). Todo valor del grafo sale escapado. */
export function sceneToSvg(s: Scene): string {
  const t = IMAGE_THEMES[s.theme]
  const out: string[] = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${s.width}" height="${s.height}" viewBox="0 0 ${s.width} ${s.height}" font-family="Inter, 'DejaVu Sans', sans-serif" font-size="${n2(s.fontSize)}" role="img">`,
    `<title>${esc(`Rastro · ${s.nodes.length}`)}</title>`,
    `<rect data-background="" width="100%" height="100%" fill="${t.background}"/>`,
    '<g data-edges="">',
  ]
  for (const e of s.edges) {
    const c = safeColor(e.color, '#9ca3af')
    out.push(`<line x1="${n2(e.x1)}" y1="${n2(e.y1)}" x2="${n2(e.x2)}" y2="${n2(e.y2)}" stroke="${c}" stroke-width="${n2(e.width)}"/>`)
    const tips: [number, number, number, number, number][] = []
    if (e.head) tips.push([e.x1, e.y1, e.x2, e.y2, e.r2])
    if (e.tail) tips.push([e.x2, e.y2, e.x1, e.y1, e.r1])
    for (const [fx, fy, tx, ty, r] of tips) {
      const pts = arrowHead(fx, fy, tx, ty, r, e.width, s.k)
      out.push(`<polygon data-arrow="" points="${pts.map(([x, y]) => `${n2(x)},${n2(y)}`).join(' ')}" fill="${c}"/>`)
    }
  }
  out.push('</g><g data-nodes="">')
  for (const n of s.nodes) {
    out.push(`<g data-node="" opacity="${n2(n.opacity)}">`)
    if (n.ring) out.push(`<circle data-ring="" cx="${n2(n.x)}" cy="${n2(n.y)}" r="${n2(n.r + 3 * s.k)}" fill="none" stroke="${safeColor(n.ring)}" stroke-width="${n2(3 * s.k)}"/>`)
    out.push(`<circle cx="${n2(n.x)}" cy="${n2(n.y)}" r="${n2(n.r)}" fill="${safeColor(n.color)}"/>`)
    const icon = safeIcon(n.icon)
    if (icon) {
      const side = n.r * 2 * 0.64
      out.push(`<image href="${esc(icon)}" x="${n2(n.x - side / 2)}" y="${n2(n.y - side / 2)}" width="${n2(side)}" height="${n2(side)}"/>`)
    }
    out.push('</g>')
  }
  out.push(`</g><g data-labels="" fill="${t.label}" stroke="${t.halo}" stroke-width="${n2(3 * s.k)}" stroke-linejoin="round" paint-order="stroke" dominant-baseline="middle">`)
  for (const n of s.nodes) {
    if (!n.label) continue
    const p = labelPlate(n, s.k)
    out.push(`<rect data-label-bg="" x="${n2(p.x)}" y="${n2(p.y)}" width="${n2(p.w)}" height="${n2(p.h)}" rx="${n2(3 * s.k)}" fill="${t.background}" stroke="none"/>`)
    out.push(`<text x="${n2(n.x + n.r + 4 * s.k)}" y="${n2(n.y)}">${esc(n.label)}</text>`)
  }
  out.push('</g>')
  if (s.legend.length) {
    const { pad, row } = LEGEND_LAYOUT
    out.push(`<g data-legend="" fill="${t.legend}" dominant-baseline="middle">`)
    s.legend.forEach((l, i) => {
      const y = s.legendY + (pad / 2 + row * i + row / 2) * s.k
      out.push(`<circle cx="${n2((pad + 6) * s.k)}" cy="${n2(y)}" r="${n2(7 * s.k)}" fill="${safeColor(l.color)}"/>`)
      const icon = safeIcon(l.icon ?? '')
      if (icon) out.push(`<image href="${esc(icon)}" x="${n2((pad + 1.5) * s.k)}" y="${n2(y - 4.5 * s.k)}" width="${n2(9 * s.k)}" height="${n2(9 * s.k)}"/>`)
      out.push(`<text x="${n2((pad + 18) * s.k)}" y="${n2(y)}">${esc(l.label)}</text>`)
    })
    if (s.legendMore > 0) {
      const y = s.legendY + (pad / 2 + row * s.legend.length + row / 2) * s.k
      out.push(`<text x="${n2((pad + 18) * s.k)}" y="${n2(y)}">+${s.legendMore}</text>`)
    }
    out.push('</g>')
  }
  out.push('</svg>')
  return out.join('')
}
