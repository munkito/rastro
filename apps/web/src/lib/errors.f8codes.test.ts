import { describe, expect, it } from 'vitest'
import i18n from '@/i18n'
import { ApiError } from '@/lib/api'
import { agentCodeText } from '@/features/agents/format'
import { runErrorText } from '@/features/transforms/runError'

// Los códigos nuevos de F8 también se explican al lanzar un transform y en las solicitudes del agente
// (revisión de frontend de F8), no solo en `errorText`.
describe('códigos de F8 fuera de errorText', () => {
  const t = i18n.getFixedT('es')
  it('lanzar un transform: demasiadas peticiones y caso purgado', () => {
    expect(runErrorText(t, new ApiError(429, 'too_many_requests'))).toMatch(/Demasiadas peticiones/)
    expect(runErrorText(t, new ApiError(409, 'case_purged'))).toMatch(/purgó/)
  })
  it('solicitudes del agente: el código guardado se explica', () => {
    expect(agentCodeText(t, 'case_purged')).toMatch(/purgó/)
    expect(agentCodeText(t, 'too_many_requests')).toMatch(/Demasiadas peticiones/)
  })
})
