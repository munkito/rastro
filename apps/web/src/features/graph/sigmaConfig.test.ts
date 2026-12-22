import { describe, expect, it, vi } from 'vitest'

// sigma pide WebGL al cargarse y jsdom no lo tiene: aquí solo se prueba la configuración de estilos
vi.mock('sigma', () => ({ default: class {} }))
vi.mock('sigma/rendering', () => ({ extremityArrow: vi.fn(), layerFill: vi.fn(), sdfCircle: vi.fn(), sdfSquare: vi.fn() }))
vi.mock('@sigma/node-image', () => ({ layerImage: vi.fn(), TextureManager: class {} }))

import { stylesFor } from './sigmaConfig'

describe('etiquetas de sigma', () => {
  it.each([
    ['dark', '#0a0c10'],
    ['light', '#ffffff'],
  ] as const)('llevan halo del fondo del lienzo (%s) y holgura para que ningún enlace las tache', (theme, canvas) => {
    const n = stylesFor(theme).nodes
    expect(n.labelBackgroundColor).toBe(canvas)
    expect(n.labelBackgroundPadding).toBeGreaterThanOrEqual(3)
  })
})
