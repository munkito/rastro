import { describe, expect, it } from 'vitest'
import { uuidv7 } from './uuid7'

describe('uuidv7', () => {
  it('tiene versión 7, variante RFC y lleva la hora en los 48 primeros bits', () => {
    const id = uuidv7(1_700_000_000_000)
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    expect(parseInt(id.replace(/-/g, '').slice(0, 12), 16)).toBeGreaterThanOrEqual(1_700_000_000_000)
  })
  it('es único y creciente, también dentro del mismo milisegundo', () => {
    const ids = Array.from({ length: 5000 }, () => uuidv7(1_800_000_000_000))
    expect(new Set(ids).size).toBe(5000)
    expect([...ids].sort()).toEqual(ids)
  })
})
