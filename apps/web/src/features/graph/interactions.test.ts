import { describe, expect, it } from 'vitest'
import { distToSegment } from './interactions'

describe('distToSegment (clic sobre un enlace)', () => {
  it('mide al segmento, no a la recta', () => {
    expect(distToSegment(5, 3, 0, 0, 10, 0)).toBe(3)
    expect(distToSegment(-4, 3, 0, 0, 10, 0)).toBe(5)
    expect(distToSegment(1, 1, 2, 2, 2, 2)).toBeCloseTo(Math.SQRT2)
  })
})
