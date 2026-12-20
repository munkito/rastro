import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return { ...real, api: vi.fn() }
})

import { ApiError, api } from '@/lib/api'
import { STATE_RETRY_MS, httpTransport } from './transport'

const empty = { format: 'columns', version: 3, entity_fields: [], entities: [], link_fields: [], links: [] }

afterEach(() => {
  vi.useRealTimers()
  vi.mocked(api).mockReset()
})

describe('GET /state ocupado (429 state_busy, auditoría F6 · F35)', () => {
  it('reintenta con espera y acaba cargando', async () => {
    vi.useFakeTimers()
    vi.mocked(api)
      .mockRejectedValueOnce(new ApiError(429, 'state_busy'))
      .mockRejectedValueOnce(new ApiError(429, 'state_busy'))
      .mockResolvedValueOnce(empty)
    const p = httpTransport('g-retry').getState()
    await vi.advanceTimersByTimeAsync(STATE_RETRY_MS[0] + STATE_RETRY_MS[1])
    await expect(p).resolves.toMatchObject({ version: 3 })
    expect(api).toHaveBeenCalledTimes(3)
  })

  it('tras agotar los reintentos devuelve el 429', async () => {
    vi.useFakeTimers()
    vi.mocked(api).mockRejectedValue(new ApiError(429, 'state_busy'))
    const p = httpTransport('g-busy').getState()
    const seen = expect(p).rejects.toMatchObject({ status: 429, code: 'state_busy' })
    await vi.advanceTimersByTimeAsync(STATE_RETRY_MS.reduce((a, b) => a + b, 0))
    await seen
    expect(api).toHaveBeenCalledTimes(STATE_RETRY_MS.length + 1)
  })

  it('otros errores no se reintentan', async () => {
    vi.mocked(api).mockRejectedValueOnce(new ApiError(403, 'forbidden'))
    await expect(httpTransport('g-403').getState()).rejects.toMatchObject({ status: 403 })
    expect(api).toHaveBeenCalledTimes(1)
  })
})
