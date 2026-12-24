import { describe, expect, it } from 'vitest'
import { isSafePattern } from './safeRegex'

describe('subconjunto seguro de match en el cliente', () => {
  it.each(['^v=spf1', '^v=DMARC1', 'v=spf1 .*-all', '^[a-z0-9.-]+$', '^(?:abc|def)$', 'a{2,5}', '\\d+\\.\\d+', '^[\\]a]+$', '(ab)+', '(ab){2}'])('vale %s', (p) =>
    expect(isSafePattern(p)).toBe(true),
  )
  it.each(['^(a|aa)+$', '(a+)+', '(.*)*', '((a)*)+', '(a?)+', '(a|b)*', '(?=a)', '\\1', '(?i)a', '(?<n>a)', 'a+b+c+d+', '[]?(.+)+$]', '[^](.+)+$]', '(.|..){40}\\x00', '(.|..)'.repeat(9), 'x'.repeat(201), '(a', 'a{1,b}', '\\\\[]|(a+)+$', '\\\\[^]|(a+)+$', 'a\\\\\\\\[](.+)+$]'])(
    'rechaza %s',
    (p) => expect(isSafePattern(p)).toBe(false),
  )
})

describe('validation de un paquete instalado (hallazgo F3)', () => {
  it('no ejecuta en el navegador una expresión con retroceso exponencial si el tipo no es propio', async () => {
    const { parseProp } = await import('../validate')
    const p = { name: 'x', type: 'string', required: false, matching: 'loose', validation: '^(a|aa)+$' } as never
    const t0 = performance.now()
    expect(parseProp(p, 'a'.repeat(44) + 'b', false)).toEqual({ ok: true, value: 'a'.repeat(44) + 'b' })
    expect(performance.now() - t0).toBeLessThan(1000)
  })
  it('la validación de un paquete instalado no se ejecuta en el navegador; la del catálogo propio sí', async () => {
    const { parseProp } = await import('../validate')
    const safe = { name: 'x', type: 'string', required: false, matching: 'loose', validation: '^[A-Z]{3}$' } as never
    expect(parseProp(safe, 'abc', false)).toEqual({ ok: true, value: 'abc' }) // valida el servidor
    expect(parseProp(safe, 'abc', true)).toEqual({ ok: false, error: 'pattern' })
    const core = { name: 'x', type: 'string', required: false, matching: 'loose', validation: '^(?=.{1,5}$)[a-z]+$' } as never
    expect(parseProp(core, 'abcdefg', true)).toEqual({ ok: false, error: 'pattern' })
    expect(parseProp(core, 'abcdefg', false)).toEqual({ ok: true, value: 'abcdefg' })
  })
})
