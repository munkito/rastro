import { describe, expect, it } from 'vitest'
import { candidates, preselected, type ConsultInfo } from './consult'

const T = (id: string, over: Partial<ConsultInfo> = {}): ConsultInfo =>
  ({ id, version: '1', display_name: id, description: '', set: 's', source: 'S', inputs: [], outputs: [], settings: {}, personal_data: false,
    active: false, disclaimer: null, disclaimer_accepted: false, requires_api_key: null, applies_to: [],
    quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over }) as ConsultInfo

describe('candidatos de «Consultar» (F6c-02)', () => {
  const list = [
    T('a'),
    T('b', { requires_api_key: 'vt', has_api_key: false }),
    T('c', { requires_api_key: 'vt', has_api_key: true }),
    T('d', { quota: { daily: 5, monthly: null, used: { day: 5, month: 9 } } }),
    T('e', { personal_data: true }),
    T('f', { optional_api_key: 'gh', has_api_key: true }),
    T('g', { disclaimer: 'Condiciones', disclaimer_accepted: false }),
    T('h', { contact_email_required: true, contact_email_missing: true }),
    T('zz'),
  ]
  const cs = candidates(list, ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'])
  const by = (id: string) => cs.find((c) => c.t.id === id)!

  it('solo los de `from`', () => expect(cs.map((c) => c.t.id)).not.toContain('zz'))
  it('sin clave, sin cuota o sin correo de contacto: bloqueados con su motivo', () => {
    expect(by('b').blocked).toBe('no_key')
    expect(by('d').blocked).toBe('quota')
    expect(by('h').blocked).toBe('contact_email')
    expect(by('c').blocked).toBeNull()
  })
  it('gasta cuota: clave obligatoria, u opcional si se tiene', () => {
    expect(by('c').spends).toBe(true)
    expect(by('f').spends).toBe(true)
    expect(by('a').spends).toBe(false)
  })
  it('condiciones sin aceptar', () => expect(by('g').disclaimerPending).toBe(true))
  it('preseleccionados: ni bloqueados ni de datos personales', () => {
    expect([...preselected(cs)].sort()).toEqual(['a', 'c', 'f', 'g'])
  })
  it('un servidor sin `has_api_key` no bloquea por clave (lo rechaza el servidor si falta)', () => {
    expect(candidates([T('x', { requires_api_key: 'vt' })], ['x'])[0]!.blocked).toBeNull()
  })
})
