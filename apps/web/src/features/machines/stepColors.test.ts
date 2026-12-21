import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createStepColors, FADE_MS, HALO_ALPHA, haloMap, HOLD_MS, STEP_COLORS, stepColor, withAlpha } from './stepColors'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

const css = readFileSync(join(__dirname, '../../ui/tokens.css'), 'utf8')
const block = (sel: string) => css.split('}').find((b) => b.includes(sel)) ?? ''
const tokens = (sel: string) => [1, 2, 3, 4, 5, 6].map((n) => block(sel).match(new RegExp(`--step-${n}:\\s*(#[0-9a-f]{6})`))?.[1])

const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}
const ratio = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p)
  return (x! + 0.05) / (y! + 0.05)
}

describe('tokens de paso', () => {
  it('los colores de sigma son los de tokens.css, en los dos temas', () => {
    expect(STEP_COLORS.dark).toEqual(tokens(":root[data-theme='dark']"))
    expect(STEP_COLORS.light).toEqual(tokens(":root[data-theme='light']"))
  })

  it.each([
    ['dark', '#0a0c10'],
    ['light', '#ffffff'],
  ] as const)('contraste ≥ 3:1 contra --canvas en %s', (theme, canvas) => {
    for (const c of STEP_COLORS[theme]) expect(ratio(c, canvas)).toBeGreaterThanOrEqual(3)
  })

  it('son cíclicos a partir del séptimo paso', () => {
    expect(stepColor(0, 'dark')).toBe(STEP_COLORS.dark[0])
    expect(stepColor(6, 'dark')).toBe(STEP_COLORS.dark[0])
    expect(stepColor(7, 'light')).toBe(STEP_COLORS.light[1])
  })
})

describe('halo por paso', () => {
  it('cada entidad lleva el color de su paso; si dos pasos la producen, el último', () => {
    const m = haloMap({ 0: ['a', 'b'], 2: ['b', 'c'] }, 'dark', 1)
    expect(m.get('a')).toBe(withAlpha(STEP_COLORS.dark[0]!, 1))
    expect(m.get('b')).toBe(withAlpha(STEP_COLORS.dark[2]!, 1))
    expect(m.size).toBe(3)
  })

  it('withAlpha da rgba', () => {
    expect(withAlpha('#0f766e', 0.85)).toBe('rgba(15,118,110,0.85)')
  })
})

describe('programación de los colores', () => {
  const setup = (reduced = false) => {
    const apply = vi.fn<(m: Map<string, string> | null) => void>()
    const sc = createStepColors({ apply, reducedMotion: () => reduced, now: () => Date.now() })
    return { apply, sc, last: () => apply.mock.calls.at(-1)![0] }
  }

  it('con el panel abierto y la ejecución en marcha se pintan al 85 %', () => {
    const { sc, last } = setup()
    sc.update({ open: true, finishedAt: null, produced: { 0: ['a'] }, theme: 'dark' })
    expect(last()!.get('a')).toBe(withAlpha(STEP_COLORS.dark[0]!, HALO_ALPHA))
  })

  it('desaparecen 60 s después del final, con un fundido de 300 ms', () => {
    const { sc, apply, last } = setup()
    sc.update({ open: true, finishedAt: Date.now(), produced: { 0: ['a'] }, theme: 'dark' })
    vi.advanceTimersByTime(HOLD_MS - 1)
    expect(last()).not.toBeNull()
    const before = apply.mock.calls.length
    vi.advanceTimersByTime(1 + FADE_MS)
    expect(last()).toBeNull()
    // pasos intermedios con menos opacidad
    const mids = apply.mock.calls.slice(before, -1).map((c) => c[0]!.get('a')!)
    expect(mids.length).toBeGreaterThan(1)
    const alphas = mids.map((s) => Number(s.match(/,([\d.]+)\)$/)![1]))
    expect([...alphas].sort((a, b) => b - a)).toEqual(alphas)
    expect(alphas.every((a) => a < HALO_ALPHA)).toBe(true)
  })

  it('con movimiento reducido no hay fundido: se quitan de golpe', () => {
    const { sc, apply, last } = setup(true)
    sc.update({ open: true, finishedAt: Date.now(), produced: { 0: ['a'] }, theme: 'dark' })
    const before = apply.mock.calls.length
    vi.advanceTimersByTime(HOLD_MS)
    expect(apply.mock.calls.length).toBe(before + 1)
    expect(last()).toBeNull()
  })

  it('cerrar el panel los quita; volver a abrirlo dentro del plazo los devuelve', () => {
    const { sc, last } = setup(true)
    const at = Date.now()
    sc.update({ open: true, finishedAt: at, produced: { 0: ['a'] }, theme: 'dark' })
    sc.update({ open: false, finishedAt: at, produced: { 0: ['a'] }, theme: 'dark' })
    expect(last()).toBeNull()
    vi.advanceTimersByTime(10_000)
    sc.update({ open: true, finishedAt: at, produced: { 0: ['a'] }, theme: 'dark' })
    expect(last()!.size).toBe(1)
  })

  it('una ejecución que terminó hace más de 60 s no pinta nada', () => {
    const { sc, apply } = setup()
    sc.update({ open: true, finishedAt: Date.now() - HOLD_MS - 1, produced: { 0: ['a'] }, theme: 'dark' })
    expect(apply.mock.calls.every((c) => c[0] === null)).toBe(true)
  })

  it('cambiar de tema recolorea', () => {
    const { sc, last } = setup()
    sc.update({ open: true, finishedAt: null, produced: { 1: ['a'] }, theme: 'dark' })
    sc.update({ open: true, finishedAt: null, produced: { 1: ['a'] }, theme: 'light' })
    expect(last()!.get('a')).toBe(withAlpha(STEP_COLORS.light[1]!, HALO_ALPHA))
  })

  it('dispose lo quita todo y cancela lo pendiente', () => {
    const { sc, apply, last } = setup()
    sc.update({ open: true, finishedAt: Date.now(), produced: { 0: ['a'] }, theme: 'dark' })
    sc.dispose()
    expect(last()).toBeNull()
    const n = apply.mock.calls.length
    vi.advanceTimersByTime(HOLD_MS * 2)
    expect(apply.mock.calls.length).toBe(n)
  })
})

/** Deuteranopía simulada (Machado et al. 2009, severidad 1) y distancia CIE76 en Lab. */
describe('deuteranopía', () => {
  const M = [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ]
  const lin = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  const sim = (hex: string) => {
    const v = [1, 3, 5].map((i) => lin(parseInt(hex.slice(i, i + 2), 16) / 255))
    return M.map((r) => Math.min(1, Math.max(0, r[0]! * v[0]! + r[1]! * v[1]! + r[2]! * v[2]!)))
  }
  const lab = ([r, g, b]: number[]) => {
    const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116)
    const X = (0.4124 * r! + 0.3576 * g! + 0.1805 * b!) / 0.95047
    const Y = 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
    const Z = (0.0193 * r! + 0.1192 * g! + 0.9505 * b!) / 1.08883
    return [116 * f(Y) - 16, 500 * (f(X) - f(Y)), 200 * (f(Y) - f(Z))]
  }
  it.each(['dark', 'light'] as const)('los seis tonos se distinguen entre sí (ΔE ≥ 15) en %s', (theme) => {
    const cs = STEP_COLORS[theme].map((c) => lab(sim(c)))
    for (let i = 0; i < cs.length; i++)
      for (let j = i + 1; j < cs.length; j++) expect(Math.hypot(...cs[i]!.map((x, k) => x - cs[j]![k]!)), `paso ${i + 1} y ${j + 1}`).toBeGreaterThanOrEqual(15)
  })
})
