import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { debounce, throttle } from './timing'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('throttle (ops_hint → refresh)', () => {
  it('la primera llamada va al momento y las demás de ese segundo se juntan en una al final', () => {
    const fn = vi.fn()
    const t = throttle(fn, 1000)
    t()
    expect(fn).toHaveBeenCalledTimes(1)
    for (let i = 0; i < 20; i++) t()
    expect(fn).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(999)
    expect(fn).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(1)
    expect(fn).toHaveBeenCalledTimes(2)
    vi.advanceTimersByTime(5000)
    expect(fn).toHaveBeenCalledTimes(2)
  })

  it('nunca más de una vez por segundo con llamadas continuas', () => {
    const fn = vi.fn()
    const t = throttle(fn, 1000)
    for (let ms = 0; ms < 10_000; ms += 50) {
      t()
      vi.advanceTimersByTime(50)
    }
    expect(fn.mock.calls.length).toBeLessThanOrEqual(11)
    expect(fn.mock.calls.length).toBeGreaterThanOrEqual(10)
  })

  it('cancel quita la llamada pendiente', () => {
    const fn = vi.fn()
    const t = throttle(fn, 1000)
    t()
    t()
    t.cancel()
    vi.advanceTimersByTime(2000)
    expect(fn).toHaveBeenCalledTimes(1)
  })
})

describe('debounce (validación en vivo)', () => {
  it('llama una vez con el último valor, 400 ms después de la última llamada', () => {
    const fn = vi.fn()
    const d = debounce(fn, 400)
    d('a')
    vi.advanceTimersByTime(300)
    d('ab')
    vi.advanceTimersByTime(399)
    expect(fn).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(fn).toHaveBeenCalledExactlyOnceWith('ab')
  })

  it('flush lo adelanta y cancel lo quita', () => {
    const fn = vi.fn()
    const d = debounce(fn, 400)
    d('x')
    d.flush()
    expect(fn).toHaveBeenCalledWith('x')
    d('y')
    d.cancel()
    vi.advanceTimersByTime(1000)
    expect(fn).toHaveBeenCalledTimes(1)
  })
})
