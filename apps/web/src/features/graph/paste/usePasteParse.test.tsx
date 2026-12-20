import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EntityType } from '@/lib/catalog.generated'
import { buildDetectors } from './detect'
import { DETECT_TYPES } from './detectFixtures'
import { pasteConfig } from './pasteSafe'
import type { PasteJob } from './pasteSafe'
import { PREVIEW_WAIT_MS, usePasteParse } from './usePasteParse'

const EVIL = { ...DETECT_TYPES[0]!, id: 'acme.Evil', regex_detect: '^(a+)+$', detect_priority: 99 } as unknown as EntityType
const real = { ...pasteConfig }

describe('usePasteParse con detectores de paquetes', () => {
  let alive: number
  let started: number
  let cancels: number
  const ds = buildDetectors([...DETECT_TYPES, EVIL])
  beforeEach(() => {
    vi.useFakeTimers()
    alive = started = cancels = 0
    pasteConfig.runner = (req): PasteJob => {
      started++
      alive++
      const done = { items: [{ value: req.text, typeId: 'rastro.Phrase' }], ignored: 0, duplicates: 0 }
      let live = true
      return {
        promise: new Promise((res) => setTimeout(() => { if (live) { alive--; res(done) } }, 50)),
        cancel: () => { if (live) { live = false; alive--; cancels++ } },
      }
    }
  })
  afterEach(() => {
    vi.useRealTimers()
    Object.assign(pasteConfig, real)
  })

  it('está pendiente al instante y el worker arranca solo tras la espera', async () => {
    const { result } = renderHook(() => usePasteParse('hola', ds, true))
    expect(result.current.pending).toBe(true)
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_WAIT_MS - 1))
    expect(started).toBe(0)
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(started).toBe(1)
    await act(() => vi.advanceTimersByTimeAsync(60))
    expect(result.current.pending).toBe(false)
    expect(result.current.r.items).toHaveLength(1)
  })

  it('al cambiar el texto se cancela el trabajo anterior y nunca hay más de uno vivo', async () => {
    const { result, rerender } = renderHook(({ t }) => usePasteParse(t, ds, true), { initialProps: { t: 'uno' } })
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_WAIT_MS + 10))
    expect(alive).toBe(1)
    await act(async () => rerender({ t: 'dos' }))
    expect(cancels).toBe(1)
    expect(alive).toBe(0)
    // el resultado viejo no se enseña como si fuera del texto nuevo
    expect(result.current.pending).toBe(true)
    rerender({ t: 'tres' })
    rerender({ t: 'cuatro' })
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_WAIT_MS + 10))
    expect(started).toBe(2)
    expect(alive).toBe(1)
  })

  it('un resultado de otros detectores o de otro hasPhrase no cuenta como fresco', async () => {
    const { result, rerender } = renderHook(({ p }) => usePasteParse('x', ds, p), { initialProps: { p: true } })
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_WAIT_MS + 60))
    expect(result.current.pending).toBe(false)
    rerender({ p: false })
    expect(result.current.pending).toBe(true)
  })
})
