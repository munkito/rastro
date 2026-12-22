import { describe, expect, it } from 'vitest'
import { safeText } from './safeText'

describe('safeText', () => {
  it('deja intacto el texto normal, con acentos y emojis simples', () => {
    expect(safeText('Ana Pérez — 日本語 😀')).toEqual({ text: 'Ana Pérez — 日本語 😀', hidden: false })
  })

  it.each([
    ['\u202E', '<U+202E>'],
    ['\u202A', '<U+202A>'],
    ['\u202D', '<U+202D>'],
    ['\u2066', '<U+2066>'],
    ['\u2069', '<U+2069>'],
    ['\u200E', '<U+200E>'],
    ['\u200F', '<U+200F>'],
    ['\u061C', '<U+061C>'],
    ['\u200B', '<U+200B>'],
    ['\u200C', '<U+200C>'],
    ['\u200D', '<U+200D>'],
    ['\u2060', '<U+2060>'],
    ['\uFEFF', '<U+FEFF>'],
    ['\u00AD', '<U+00AD>'],
    ['\u2028', '<U+2028>'],
    ['\u0000', '<U+0000>'],
    ['\u0007', '<U+0007>'],
    ['\u001B', '<U+001B>'],
    ['\u007F', '<U+007F>'],
    ['\u0085', '<U+0085>'],
    ['\u009F', '<U+009F>'],
    ['\r', '<U+000D>'],
  ])('escapa %j de forma visible', (ch, esc) => {
    expect(safeText(`a${ch}b`)).toEqual({ text: `a${esc}b`, hidden: true })
  })

  it('el ejemplo del hallazgo F11 queda legible y marcado', () => {
    const r = safeText('https://x@evil.example/\u202Emoc.lapyap')
    expect(r.hidden).toBe(true)
    expect(r.text).toBe('https://x@evil.example/<U+202E>moc.lapyap')
    expect(r.text).not.toMatch(/[\u202A-\u202E]/)
  })

  it('con multiline conserva saltos de línea y tabuladores, y escapa el resto', () => {
    expect(safeText('a\nb\tc', { multiline: true })).toEqual({ text: 'a\nb\tc', hidden: false })
    expect(safeText('a\nb', { multiline: false })).toEqual({ text: 'a<U+000A>b', hidden: true })
    expect(safeText('a\n\u202Eb', { multiline: true })).toEqual({ text: 'a\n<U+202E>b', hidden: true })
  })

  it('sin multiline, el tabulador también se escapa', () => {
    expect(safeText('a\tb').text).toBe('a<U+0009>b')
  })

  it('un punto de código fuera del plano básico se escribe con todos sus dígitos', () => {
    expect(safeText('\u{E0041}')).toEqual({ text: '<U+E0041>', hidden: true })
  })

  it('no confunde un texto que ya contiene «<U+202E>» literal con uno oculto', () => {
    expect(safeText('<U+202E>')).toEqual({ text: '<U+202E>', hidden: false })
  })

  it('tolera null, undefined y valores que no son texto', () => {
    expect(safeText(null)).toEqual({ text: '', hidden: false })
    expect(safeText(undefined)).toEqual({ text: '', hidden: false })
    expect(safeText(42)).toEqual({ text: '42', hidden: false })
  })

  it.each([
    ['\u3164', '<U+3164>'],
    ['\u115F', '<U+115F>'],
    ['\uFFA0', '<U+FFA0>'],
    ['\u034F', '<U+034F>'],
    ['\u{E0100}', '<U+E0100>'],
    ['\u180B', '<U+180B>'],
  ])('escapa también los caracteres invisibles que no son de control (%j)', (ch, esc) => {
    expect(safeText(`a${ch}b`)).toEqual({ text: `a${esc}b`, hidden: true })
  })

  it('en un valor de una línea, los espacios que no son el normal se escriben (finos, de no separación)', () => {
    expect(safeText('evil\u200Acom')).toEqual({ text: 'evil<U+200A>com', hidden: true })
    expect(safeText('a\u00A0b')).toEqual({ text: 'a<U+00A0>b', hidden: true })
  })

  it('en un texto de varias líneas, un espacio de no separación se deja (tipografía normal)', () => {
    expect(safeText('a\u00A0b', { multiline: true })).toEqual({ text: 'a\u00A0b', hidden: false })
  })

  it('el selector de presentación emoji (U+FE0F) no es un disfraz: se deja', () => {
    expect(safeText('\u2764\uFE0F')).toEqual({ text: '\u2764\uFE0F', hidden: false })
  })
})
