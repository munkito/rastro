import { describe, expect, it } from 'vitest'
import { frame, LABEL_MAX_NODES, MAX_SIDE, type RawScene } from './scene'
import { sceneToSvg } from './svg'

/** 50.000 entidades repartidas por un plano de 40.000 px y ~50.000 enlaces, repetible. */
function big(): RawScene {
  let seed = 7
  const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31)
  const nodes = Array.from({ length: 50_000 }, (_, i) => ({ id: `n${i}`, x: rnd() * 40_000, y: rnd() * 40_000, r: 12, color: '#3b82f6', label: `entidad-${i}.example.com`, icon: '', opacity: 1 }))
  const edges = Array.from({ length: 50_000 }, (_, i) => ({ source: `n${i}`, target: `n${Math.floor(rnd() * 50_000)}`, color: '#888888', width: 1, head: true, tail: false }))
  return { nodes, edges, legend: [] }
}

describe('imagen de 50.000 entidades', () => {
  const raw = big()
  it(`el PNG a 2× no pasa de ${MAX_SIDE} px por lado y se encuadra en menos de 1 s`, () => {
    const t = performance.now()
    const s = frame(raw, { scope: 'graph', viewport: { width: 1200, height: 800 }, scale: 2, theme: 'light', labels: raw.nodes.length <= LABEL_MAX_NODES })
    expect(performance.now() - t).toBeLessThan(1000)
    expect(Math.max(s.width, s.height)).toBeLessThanOrEqual(MAX_SIDE)
    expect(s.nodes.every((n) => n.label === '')).toBe(true)
  })
  it('el SVG (que la interfaz ya no ofrece a este tamaño) se serializa en menos de 3 s', () => {
    const s = frame(raw, { scope: 'graph', viewport: { width: 1200, height: 800 }, scale: 1, theme: 'light', labels: false })
    const t = performance.now()
    expect(sceneToSvg(s).length).toBeGreaterThan(1_000_000)
    expect(performance.now() - t).toBeLessThan(3000)
  })
})
