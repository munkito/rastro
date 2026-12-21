import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLiveValidation, VALIDATE_MS } from './useLiveValidation'

const ok = (problems: unknown[] = []) => ({ valid: problems.length === 0, available: true, problems, confirm_steps: [], disclaimers: [] })

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

function mock(reply: (yaml: string) => Promise<Response>) {
  const fn = vi.fn(async (_u: string | URL | Request, init: RequestInit = {}) => {
    const yaml = JSON.parse(String(init.body)).yaml as string
    if (init.signal?.aborted) throw new DOMException('aborted', 'AbortError')
    return reply(yaml)
  })
  vi.stubGlobal('fetch', fn)
  return fn
}
const json = (b: unknown) => Promise.resolve(new Response(JSON.stringify(b), { status: 200 }))

describe('validación en vivo', () => {
  it('valida 400 ms después de la última pulsación, una sola vez', async () => {
    const fetch = mock(() => json(ok()))
    const { result, rerender } = renderHook(({ y }) => useLiveValidation(y), { initialProps: { y: 'a' } })
    expect(result.current.phase).toBe('validating')
    rerender({ y: 'ab' })
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS - 50))
    rerender({ y: 'abc' })
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS - 1))
    expect(fetch).not.toHaveBeenCalled()
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String(fetch.mock.calls[0]![1]!.body))).toEqual({ yaml: 'abc' })
    expect(fetch.mock.calls[0]![0]).toBe('/api/machines/validate')
    expect(result.current.phase).toBe('done')
  })

  it('una respuesta que llega tarde no pisa la nueva', async () => {
    let resolveFirst: (r: Response) => void = () => {}
    mock((y) => (y === 'uno' ? new Promise<Response>((r) => (resolveFirst = r)) : json(ok([{ path: 'steps', line: 2, col: 1, code: 'x', message: 'nuevo' }]))))
    const { result, rerender } = renderHook(({ y }) => useLiveValidation(y), { initialProps: { y: 'uno' } })
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS))
    rerender({ y: 'dos' })
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS))
    await act(async () => resolveFirst(new Response(JSON.stringify(ok([{ path: 'a', line: 1, col: 1, code: 'y', message: 'viejo' }])), { status: 200 })))
    expect(result.current.phase).toBe('done')
    if (result.current.phase === 'done') expect(result.current.result.problems[0]!.message).toBe('nuevo')
  })

  it('un error de red deja el estado de error con el último resultado', async () => {
    mock(() => Promise.reject(new TypeError('red')))
    const { result } = renderHook(() => useLiveValidation('x'))
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS))
    expect(result.current.phase).toBe('error')
  })

  it('apagado no valida', async () => {
    const fetch = mock(() => json(ok()))
    renderHook(() => useLiveValidation('x', false))
    await act(() => vi.advanceTimersByTimeAsync(VALIDATE_MS * 3))
    expect(fetch).not.toHaveBeenCalled()
  })
})
