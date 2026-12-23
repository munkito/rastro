import { describe, expect, it } from 'vitest'
import { isSafePattern } from './safeRegex'

describe('subconjunto seguro de match en el cliente', () => {
  it.each(['^v=spf1', '^v=DMARC1', 'v=spf1 .*-all', '^[a-z0-9.-]+$', '^(?:abc|def)$', 'a{2,5}', '\\d+\\.\\d+', '^[\\]a]+$', '(ab)+'])('vale %s', (p) =>
    expect(isSafePattern(p)).toBe(true),
  )
  it.each(['^(a|aa)+$', '(a+)+', '(.*)*', '((a)*)+', '(a?)+', '(a|b)*', '(?=a)', '\\1', '(?i)a', '(?<n>a)', 'a+b+c+d+', 'x'.repeat(201), '(a', 'a{1,b}'])(
    'rechaza %s',
    (p) => expect(isSafePattern(p)).toBe(false),
  )
})
