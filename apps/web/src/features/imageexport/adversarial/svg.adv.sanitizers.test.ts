import { describe, expect, it } from 'vitest'
import { esc, safeColor, safeIcon } from '../svg'
import { assertSane, NASTY, node, render } from './helpers'

describe('esc', () => {
  it('escapes the five XML special characters', () => {
    const out = esc(`<>&"'`)
    expect(out).not.toMatch(/[<>"']/)
    expect(out).not.toMatch(/&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);)/i)
  })

  it('does not double-unescape: &amp; becomes &amp;amp;', () => {
    expect(esc('&amp;')).toBe('&amp;amp;')
  })

  it('round-trips through an XML parser for every nasty input', () => {
    for (const s of NASTY) {
      const doc = new DOMParser().parseFromString(`<r xmlns="http://www.w3.org/2000/svg" a="${esc(s)}">${esc(s)}</r>`, 'image/svg+xml')
      expect(doc.getElementsByTagName('parsererror').length, JSON.stringify(s.slice(0, 40))).toBe(0)
    }
  })

  it('removes characters illegal in XML 1.0', () => {
    const out = esc('a\u0000b\u0001c\u000bd\u000ce￾f￿g')
    // eslint-disable-next-line no-control-regex
    expect(out).not.toMatch(/[\u0000-\u0008\u000b\u000c\u000e-\u001f￾￿]/)
    expect(out).toContain('a')
    expect(out).toContain('g')
  })

  it('removes lone surrogates', () => {
    expect(esc('x\uD800y\uDC00z')).not.toMatch(/[\uD800-\uDFFF]/)
  })

  it('keeps tab, newline, CR and well-formed emoji', () => {
    const out = esc('a\tb\nc😀')
    expect(out).toContain('😀')
    expect(out).toContain('a')
  })

  it('handles the empty string and very long input', () => {
    expect(esc('')).toBe('')
    expect(esc('<'.repeat(100000)).length).toBe(4 * 100000)
  })
})

describe('safeColor', () => {
  const fallback = '#123456'
  const bad = [
    'red;background:url(x)',
    'red" onload="x',
    "red' onload='x",
    'url(javascript:alert(1))',
    'url(http://evil/x)',
    'expression(alert(1))',
    'var(--x)',
    '<script>',
    '#fff;fill:url(#a)',
    '#ggg',
    '#12',
    '#1234567890',
    'rgb(0,0,0);x',
    'rgb(0,0,0) url(x)',
    '\u0000#fff',
    '/* c */red',
    'red\n;x:y',
    '',
    '   ',
    'javascript:alert(1)',
    '}{',
    '\\72 ed',
  ]
  it.each(bad.map((b) => [b]))('rejects %j', (c) => {
    const out = safeColor(c, fallback)
    expect(out).toBe(fallback)
  })

  it('returns a fallback for undefined', () => {
    expect(safeColor(undefined, fallback)).toBe(fallback)
  })

  it('has a usable default fallback', () => {
    const out = safeColor('url(javascript:1)')
    expect(typeof out).toBe('string')
    expect(out.length).toBeGreaterThan(0)
    expect(out).not.toMatch(/url|javascript|;|"|'|</i)
  })

  it.each([['#fff'], ['#FFFFFF'], ['#ffffff80'], ['rgb(1,2,3)'], ['rgba(1, 2, 3, 0.5)']])('accepts %s', (c) => {
    expect(safeColor(c, fallback)).toBe(c)
  })

  it('never lets a hostile value reach the SVG', () => {
    const svg = render({ nodes: [node('a', { color: 'red;background:url(http://evil/x)' })] })
    expect(svg).not.toContain('evil')
    assertSane(svg)
  })
})

describe('safeIcon', () => {
  const ok = 'data:image/svg+xml;base64,PHN2Zy8+'
  const okPng = 'data:image/png;base64,iVBORw0KGgo='
  it('allows inline svg and png data URIs', () => {
    expect(safeIcon(ok)).toBe(ok)
    expect(safeIcon(okPng)).toBe(okPng)
    expect(safeIcon('data:image/svg+xml;utf8,%3Csvg%2F%3E')).not.toBe('')
  })

  const bad = [
    '',
    'data:text/html;base64,PHNjcmlwdD4=',
    'data:text/html,<script>alert(1)</script>',
    'data:application/javascript,alert(1)',
    'data:image/gif;base64,R0lGOD',
    'data:image/svg+xml',
    'javascript:alert(1)',
    ' javascript:alert(1)',
    '\tjavascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    'java\nscript:alert(1)',
    'http://evil/x.png',
    'https://evil/x.png',
    '//evil/x.png',
    'file:///etc/passwd',
    '/relative.png',
    'x.png',
    ' ' + ok,
    '\n' + ok,
    'xdata:image/png;base64,AAAA',
    'blob:http://evil/abc',
    'url(data:image/png;base64,AAAA)',
  ]
  it.each(bad.map((b) => [b]))('rejects %j', (s) => {
    expect(safeIcon(s)).toBe('')
  })

  it('treats the scheme case-insensitively: DATA:IMAGE/PNG is either allowed verbatim or rejected, never mangled', () => {
    const s = 'DATA:IMAGE/PNG;base64,AAAA'
    const out = safeIcon(s)
    expect(out === '' || out === s || out.toLowerCase() === s.toLowerCase()).toBe(true)
  })

  it('a hostile icon never reaches the SVG as a script or external href', () => {
    for (const icon of ['javascript:alert(1)', 'https://evil/x.png', 'data:text/html,<script>1</script>']) {
      const svg = render({ nodes: [node('a', { icon })] })
      assertSane(svg)
      expect(svg).not.toContain('evil')
    }
  })

  it('a payload glued to a valid icon cannot break out of the attribute', () => {
    for (const tail of ['"/><script>alert(1)</script>', '" onload="alert(1)', "' onload='alert(1)", '<', ' ', '\n']) {
      assertSane(render({ nodes: [node('a', { icon: ok + tail })] }))
    }
  })

  it('a valid icon is embedded as image data URI', () => {
    const svg = render({ nodes: [node('a', { icon: okPng })] })
    const doc = assertSane(svg)
    expect(svg).toContain(okPng)
    expect(doc.getElementsByTagName('image').length).toBeGreaterThan(0)
  })

  it('a 10 MB icon does not hang or corrupt the output', () => {
    const big = 'data:image/png;base64,' + 'A'.repeat(10_000_000)
    const out = safeIcon(big)
    expect(out === '' || out === big).toBe(true)
  })
})
