import type { EntityType } from '@/lib/catalog.generated'
import { describe, expect, it } from 'vitest'
import { avoidOverlap, buildDetectors, detectType, gridPositions, MAX_PASTE, MIN_SPACING, parsePaste, spacingFor } from './detect'
import { DETECT_TYPES } from './detectFixtures'

const det = buildDetectors(DETECT_TYPES)
const parse = (s: string, phrase = true) => parsePaste(s, det, phrase)
const types = (s: string) => parse(s).items.map((i) => `${i.typeId.split('.')[1]}:${i.value}`)

describe('detección por regex_detect', () => {
  it('prueba primero el número más alto', () => {
    expect(det.map((d) => d.priority)).toEqual([...det.map((d) => d.priority)].sort((a, b) => b - a))
    expect(det[0]!.typeId).toBe('rastro.URL')
  })

  it('una URL gana a un dominio y un correo gana a un dominio', () => {
    expect(detectType('https://ejemplo.com/a', det)).toBe('rastro.URL')
    expect(detectType('ana@ejemplo.com', det)).toBe('rastro.EmailAddress')
    expect(detectType('ejemplo.com', det)).toBe('rastro.Domain')
  })

  it('distingue IP, hashes y teléfonos', () => {
    expect(detectType('192.0.2.1', det)).toBe('rastro.IPv4Address')
    expect(detectType('2001:db8::1', det)).toBe('rastro.IPv6Address')
    expect(detectType('d41d8cd98f00b204e9800998ecf8427e', det)).toBe('rastro.MD5Hash')
    expect(detectType('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', det)).toBe('rastro.SHA256Hash')
    expect(detectType('+34 600 123 456', det)).toBe('rastro.PhoneNumber')
  })

  it('una expresión inválida del catálogo se salta sin romper nada', () => {
    const bad = { ...DETECT_TYPES[0]!, id: 'rastro.Bad', regex_detect: '([', detect_priority: 99 } as unknown as EntityType
    expect(buildDetectors([bad, ...DETECT_TYPES]).some((d) => d.typeId === 'rastro.Bad')).toBe(false)
  })

  it('a igual prioridad el orden es estable (por id)', () => {
    const a = { ...DETECT_TYPES[0]!, id: 'rastro.B', regex_detect: 'x', detect_priority: 5 } as unknown as EntityType
    const b = { ...DETECT_TYPES[0]!, id: 'rastro.A', regex_detect: 'y', detect_priority: 5 } as unknown as EntityType
    expect(buildDetectors([a, b]).map((d) => d.typeId)).toEqual(['rastro.A', 'rastro.B'])
  })
})

describe('parsePaste', () => {
  it('una entidad por línea, con su tipo', () => {
    expect(types('192.0.2.1\nejemplo.com\nana@ejemplo.com\r\nhttps://x.org/p')).toEqual([
      'IPv4Address:192.0.2.1', 'Domain:ejemplo.com', 'EmailAddress:ana@ejemplo.com', 'URL:https://x.org/p',
    ])
  })

  it('una línea con varios valores se parte en tokens y se descarta lo que no casa', () => {
    const r = parse('ver 192.0.2.1, ejemplo.com; y <ana@ejemplo.com>')
    expect(r.items.map((i) => i.value)).toEqual(['192.0.2.1', 'ejemplo.com', 'ana@ejemplo.com'])
    expect(r.ignored).toBe(2) // «ver» y «y»
  })

  it('un teléfono con espacios no se rompe en tokens', () => {
    expect(types('+34 600 123 456')).toEqual(['PhoneNumber:+34 600 123 456'])
  })

  it('lo que no casa con nada es una frase', () => {
    expect(types('Reunión con el sospechoso')).toEqual(['Phrase:Reunión con el sospechoso'])
    expect(parse('Reunión con el sospechoso').ignored).toBe(0)
  })

  it('sin tipo Phrase en el catálogo, esas líneas se descartan y se cuentan', () => {
    const r = parse('hola mundo\n192.0.2.1', false)
    expect(r.items).toHaveLength(1)
    expect(r.ignored).toBe(1)
  })

  it('los repetidos se cuentan y se funden', () => {
    const r = parse('a.com\na.com\nA.com')
    expect(r.items.map((i) => i.value)).toEqual(['a.com', 'A.com'])
    expect(r.duplicates).toBe(1)
  })

  it('ignora líneas vacías, descarta las de más de 2.048 caracteres y no revienta con basura', () => {
    expect(parse('\n  \n\t\n').items).toEqual([])
    const r = parse(`${'a'.repeat(3000)}\n192.0.2.1`)
    expect(r.items).toHaveLength(1)
    expect(r.ignored).toBe(1)
    expect(() => parse('\u0000\ud800 ‮%%%%\n' + '(('.repeat(10000))).not.toThrow()
  })

  it('no pasa de MAX_PASTE entidades', () => {
    const text = Array.from({ length: MAX_PASTE + 10 }, (_, i) => `h${i}.com`).join('\n')
    const r = parse(text)
    expect(r.items).toHaveLength(MAX_PASTE)
    expect(r.ignored).toBe(10)
  })
})

describe('gridPositions', () => {
  it('rejilla casi cuadrada y centrada', () => {
    const p = gridPositions(9, 100, 200, 10)
    expect(p).toHaveLength(9)
    const xs = p.map((q) => q.x)
    expect(Math.min(...xs)).toBe(90)
    expect(Math.max(...xs)).toBe(110)
    expect(new Set(p.map((q) => `${q.x},${q.y}`)).size).toBe(9)
    expect(gridPositions(0, 0, 0)).toEqual([])
  })
})

describe('separación de la rejilla de pegado', () => {
  it('por defecto deja al menos 120 px entre nodos', () => {
    expect(MIN_SPACING).toBe(120)
    const p = gridPositions(4, 0, 0)
    expect(Math.abs(p[1]!.x - p[0]!.x)).toBeGreaterThanOrEqual(120)
  })

  it('crece con las etiquetas largas, con tope, y nunca baja de 120', () => {
    expect(spacingFor([])).toBe(120)
    expect(spacingFor(['a.com', '10.0.0.1'])).toBe(120)
    expect(spacingFor(['x'.repeat(30)])).toBeGreaterThan(120)
    expect(spacingFor(['x'.repeat(30)])).toBeLessThan(spacingFor(['x'.repeat(40)]))
    expect(spacingFor(['x'.repeat(2000)])).toBe(280)
  })
})

describe('rejilla de pegado sin tapar nodos existentes', () => {
  // Visto en la verificación de F1: un dominio en (0, 0) y un pegado centrado en (0, 0) dejaban una
  // IP encima del dominio, con su icono y su etiqueta tapando los del dominio.
  const near = (a: { x: number; y: number }, b: { x: number; y: number }, d: number) => Math.hypot(a.x - b.x, a.y - b.y) < d

  it('sin nodos cerca deja la rejilla donde estaba', () => {
    const grid = gridPositions(4, 0, 0)
    expect(avoidOverlap(grid, [{ x: 5000, y: 5000 }], 120)).toEqual(grid)
  })

  it('si un punto cae sobre un nodo existente, desplaza la rejilla entera hasta dejarla libre', () => {
    const existing = [{ x: 0, y: 0 }, { x: 60, y: 60 }, { x: -200, y: 130 }]
    const grid = gridPositions(9, 0, 0)
    const out = avoidOverlap(grid, existing, 120)
    expect(out).toHaveLength(9)
    for (const p of out) for (const e of existing) expect(near(p, e, 60)).toBe(false)
    // se mueve como bloque: las separaciones internas no cambian
    expect(out[1]!.x - out[0]!.x).toBe(grid[1]!.x - grid[0]!.x)
  })

  it('con muchos nodos existentes sigue terminando y devuelve puntos libres', () => {
    const existing = gridPositions(2500, 0, 0, 60)
    const out = avoidOverlap(gridPositions(100, 0, 0), existing, 120)
    for (const p of out) for (const e of existing) expect(near(p, e, 60)).toBe(false)
  })
})
