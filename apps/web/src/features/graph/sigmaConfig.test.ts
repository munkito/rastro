import { describe, expect, it, vi } from 'vitest'

// sigma pide WebGL al cargarse y jsdom no lo tiene: aquí solo se prueba la configuración de estilos
vi.mock('sigma', () => ({ default: class {} }))
vi.mock('sigma/rendering', () => ({ extremityArrow: vi.fn(), layerFill: vi.fn(), sdfCircle: vi.fn(), sdfSquare: vi.fn() }))
vi.mock('@sigma/node-image', () => ({ layerImage: vi.fn(), TextureManager: class {} }))

import { LABEL_BG_PAD_PX, LABEL_MARGIN_PX, RING_PX, stylesFor } from './sigmaConfig'

describe('etiquetas de sigma', () => {
  it.each([
    ['dark', '#0a0c10'],
    ['light', '#ffffff'],
  ] as const)('llevan halo del fondo del lienzo (%s) y holgura para que ningún enlace las tache', (theme, canvas) => {
    const n = stylesFor(theme).nodes
    expect(n.labelBackgroundColor).toBe(canvas)
    expect(n.labelBackgroundPadding).toBeGreaterThanOrEqual(3)
  })

  // sigma 4.1.2 pinta la placa de la etiqueta después de los nodos y sus aros (backdrop), a `radio + margen` del
  // centro y con la holgura también hacia el nodo: si la holgura come el margen, la placa tapa el aro de selección
  it('la placa de la etiqueta no tapa el aro de selección ni el marcado del nodo', () => {
    const n = stylesFor('dark').nodes
    expect(n.labelBackgroundPadding).toBe(LABEL_BG_PAD_PX)
    expect(LABEL_MARGIN_PX - LABEL_BG_PAD_PX).toBeGreaterThan(RING_PX)
    expect(n.backdropPadding.else).toBe(RING_PX)
  })
})
