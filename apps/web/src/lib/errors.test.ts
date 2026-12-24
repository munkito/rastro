import { describe, expect, it } from 'vitest'
import i18n from '@/i18n'
import { ApiError } from './api'
import { errorText } from './errors'

describe('errorText (F8)', () => {
  const t = i18n.getFixedT('es')
  it('el límite general de la API y el caso purgado tienen su propio texto', () => {
    expect(errorText(t, new ApiError(429, 'too_many_requests'))).toMatch(/Demasiadas peticiones/)
    expect(errorText(t, new ApiError(409, 'case_purged'))).toMatch(/purgó/)
  })
})
