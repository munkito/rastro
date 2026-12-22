import { describe, expect, it } from 'vitest'
import i18n from '@/i18n'
import './texts'
import { remaining } from './timing'

const text = (ms: number) => {
  const r = remaining(ms)
  return i18n.getFixedT('es')(`machines.prompt.left_${r.key}`, { n: r.n, h: r.h, m: r.m })
}

describe('cuenta atrás del plazo de la pregunta', () => {
  it.each([
    [0, 'ahora'],
    [-5000, 'ahora'],
    [1, 'en 1 s'],
    [59_000, 'en 59 s'],
    [60_000, 'en 1 min'],
    [61_000, 'en 2 min'],
    [3_600_000, 'en 1 h'],
    [3_660_000, 'en 1 h 1 min'],
    [7_200_000, 'en 2 h'],
  ])('%i ms → «%s»', (ms, out) => {
    expect(text(ms)).toBe(out)
  })
})
