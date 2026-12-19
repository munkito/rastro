import { afterEach, describe, expect, it, vi } from 'vitest'
import * as prefs from '../../viewlets/prefs'
import { newCond, type Draft } from '../filterDraft'
import { deleteFilter, fromPrefs, MAX_FILTER_NAME, MAX_FILTERS, sanitizeDraft, saveFilter, useSavedFilters } from '../savedFilters'

const draft: Draft = { mode: 'and', conds: [newCond('type', 'rastro.Domain')] }
const ok = { mode: 'and', conds: [{ kind: 'type', choice: 'a', name: 'value', op: 'contains', value: '', value2: '' }] }

afterEach(() => {
  useSavedFilters.setState({ graphId: null, list: [] })
  vi.restoreAllMocks()
})

const hasPolluted = () => ({}).hasOwnProperty.call({}, 'polluted') || ({} as Record<string, unknown>).polluted !== undefined

describe('F3b-01 filtros guardados: sanitizeDraft con datos hostiles del servidor', () => {
  it('F3b-01: todo lo que no es un objeto devuelve null', () => {
    for (const x of [undefined, null, 0, 1, NaN, '', 'x', true, false, [], [1], () => 1, Symbol('s'), 10n]) {
      expect(sanitizeDraft(x as unknown)).toBeNull()
    }
  })

  it('F3b-01: modo inválido o ausente devuelve null', () => {
    for (const mode of [undefined, null, 'AND', 'xor', 1, {}, ['and'], ' and']) {
      expect(sanitizeDraft({ mode, conds: [] })).toBeNull()
    }
  })

  it('F3b-01: conds que no es array devuelve null o lista vacía, nunca revienta', () => {
    for (const conds of [undefined, null, 'x', 5, {}, { length: 3 }, { 0: ok.conds[0], length: 1 }]) {
      let r: Draft | null = null
      expect(() => (r = sanitizeDraft({ mode: 'and', conds }))).not.toThrow()
      if (r) expect(Array.isArray((r as Draft).conds)).toBe(true)
    }
  })

  it('F3b-01: una condición con kind desconocido descarta todo el borrador', () => {
    for (const kind of ['eval', '__proto__', 'constructor', 'toString', undefined, 3, null, '']) {
      expect(sanitizeDraft({ mode: 'and', conds: [{ kind }] })).toBeNull()
    }
  })

  it('F3b-01: el kind admite solo los de la lista, aunque herede de Object.prototype', () => {
    expect(sanitizeDraft({ mode: 'and', conds: [{ kind: 'hasOwnProperty' }] })).toBeNull()
    expect(sanitizeDraft({ mode: 'and', conds: [{ kind: 'valueOf' }] })).toBeNull()
  })

  it('F3b-01: las condiciones que no son objeto se descartan o invalidan, sin lanzar', () => {
    for (const c of [null, 1, 'x', [], undefined, true]) {
      expect(() => sanitizeDraft({ mode: 'and', conds: [c] })).not.toThrow()
    }
  })

  it('F3b-01: op desconocido vuelve al valor por defecto («contains»), no se copia', () => {
    for (const op of ['<script>', '__proto__', 'constructor', 7, null, {}, 'EQ']) {
      const r = sanitizeDraft({ mode: 'and', conds: [{ kind: 'prop', op }] })
      expect(r!.conds[0]!.op).toBe('contains')
    }
  })

  it('F3b-01: campos de texto con tipos erróneos se vuelven cadena vacía', () => {
    const r = sanitizeDraft({ mode: 'or', conds: [{ kind: 'prop', choice: 5, name: {}, value: [1], value2: null }] })!
    expect(r.conds[0]!.choice).toBe('')
    expect(r.conds[0]!.value).toBe('')
    expect(r.conds[0]!.value2).toBe('')
    expect(typeof r.conds[0]!.name).toBe('string')
  })

  it('F3b-01: textos larguísimos se recortan (no se guarda 1 MB por campo)', () => {
    const big = 'x'.repeat(1_000_000)
    const r = sanitizeDraft({ mode: 'and', conds: [{ kind: 'prop', choice: big, name: big, value: big, value2: big }] })!
    for (const f of ['choice', 'name', 'value', 'value2'] as const) expect(r.conds[0]![f].length).toBeLessThanOrEqual(10_000)
  })

  it('F3b-01: demasiadas condiciones: se descarta el borrador o se recorta, nunca más de 50 (el diálogo no sale de ahí)', () => {
    const many = { mode: 'and', conds: Array.from({ length: 5000 }, () => ok.conds[0]) }
    const r = sanitizeDraft(many)
    if (r) expect(r.conds.length).toBeLessThanOrEqual(50)
    expect(sanitizeDraft({ mode: 'and', conds: Array.from({ length: 51 }, () => ok.conds[0]) })?.conds.length ?? 0).toBeLessThanOrEqual(50)
  })

  it('F3b-01: exactamente 50 condiciones es válido', () => {
    const r = sanitizeDraft({ mode: 'and', conds: Array.from({ length: 50 }, () => ok.conds[0]) })
    expect(r?.conds).toHaveLength(50)
  })

  it('F3b-01: «__proto__» en el JSON no contamina Object.prototype', () => {
    const evil = JSON.parse(
      '{"mode":"and","__proto__":{"polluted":1},"conds":[{"kind":"type","__proto__":{"polluted":1},"constructor":{"prototype":{"polluted":1}}}]}',
    )
    const r = sanitizeDraft(evil)
    expect(hasPolluted()).toBe(false)
    expect((r as unknown as Record<string, unknown> | null)?.polluted).toBeUndefined()
    expect(Object.keys(r?.conds[0] ?? {}).sort()).toEqual(['choice', 'kind', 'name', 'op', 'value', 'value2'])
  })

  it('F3b-01: claves extra no se copian al borrador resultante', () => {
    const r = sanitizeDraft({ mode: 'and', extra: 1, conds: [{ kind: 'type', evil: 'x', onclick: 'y' }] })!
    expect(Object.keys(r).sort()).toEqual(['conds', 'mode'])
    expect(Object.keys(r.conds[0]!).sort()).toEqual(['choice', 'kind', 'name', 'op', 'value', 'value2'])
  })

  it('F3b-01: el resultado no comparte referencias con la entrada (mutarla después no lo cambia)', () => {
    const input = { mode: 'and', conds: [{ kind: 'type', choice: 'a' }] }
    const r = sanitizeDraft(input)!
    input.conds[0]!.choice = 'MUTADO'
    input.conds.push({ kind: 'type', choice: 'b' })
    expect(r.conds).toHaveLength(1)
    expect(r.conds[0]!.choice).toBe('a')
  })

  it('F3b-01: un objeto sin prototipo (Object.create(null)) se acepta como objeto', () => {
    const o = Object.create(null) as Record<string, unknown>
    o.mode = 'or'
    o.conds = []
    expect(() => sanitizeDraft(o)).not.toThrow()
  })
})

describe('F3b-01 filtros guardados: fromPrefs', () => {
  const f = (name: unknown, filter: unknown = ok) => ({ name, filter })

  it('F3b-01: sin filtros, filtros no-array o prefs raras devuelve []', () => {
    for (const p of [
      {},
      { filters: undefined },
      { filters: null },
      { filters: 'x' },
      { filters: 5 },
      { filters: {} },
      { filters: { length: 2 } },
    ]) {
      expect(fromPrefs(p as never)).toEqual([])
    }
  })

  it('F3b-01: entradas que no son objeto, sin nombre o con nombre vacío se descartan', () => {
    const r = fromPrefs({ filters: [null, 3, 'x', [], f(undefined), f(7), f(''), f('   '), f({}), f('bueno')] as never })
    expect(r.map((x) => x.name)).toEqual(['bueno'])
  })

  it('F3b-01: un filtro con borrador inválido se descarta, los demás siguen', () => {
    const r = fromPrefs({ filters: [f('a', { mode: 'zz', conds: [] }), f('b'), f('c', null)] as never })
    expect(r.map((x) => x.name)).toEqual(['b'])
  })

  it('F3b-01: el nombre se recorta (trim) y se limita a 80 caracteres', () => {
    const r = fromPrefs({ filters: [f('  hola  '), f('y'.repeat(5000))] as never })
    expect(r[0]!.name).toBe('hola')
    expect(r[1]!.name.length).toBeLessThanOrEqual(MAX_FILTER_NAME)
    expect(r[1]!.name.length).toBeGreaterThan(0)
  })

  it('F3b-01: nunca devuelve más de 50 aunque el servidor mande miles', () => {
    const filters = Array.from({ length: 10_000 }, (_, i) => f(`n${i}`))
    const r = fromPrefs({ filters } as never)
    expect(r.length).toBeLessThanOrEqual(MAX_FILTERS)
    expect(r.length).toBe(MAX_FILTERS)
    expect(r[0]!.name).toBe('n0')
  })

  it('F3b-01: nombres duplicados (también tras recortar) no producen dos filtros con el mismo nombre', () => {
    const r = fromPrefs({ filters: [f('x'), f('x'), f(' x '), f('x ')] as never })
    const names = r.map((x) => x.name)
    expect(new Set(names).size).toBe(names.length)
  })

  it('F3b-01: el nombre «__proto__» o «constructor» no contamina ni rompe', () => {
    const r = fromPrefs({ filters: [f('__proto__'), f('constructor'), f('toString'), f('hasOwnProperty')] as never })
    expect(hasPolluted()).toBe(false)
    expect(r.map((x) => x.name)).toEqual(['__proto__', 'constructor', 'toString', 'hasOwnProperty'])
  })

  it('F3b-01: un array con huecos y propiedades raras no lanza', () => {
    const arr: unknown[] = []
    arr[3] = f('c')
    arr[10] = f('d')
    expect(() => fromPrefs({ filters: arr } as never)).not.toThrow()
    expect(fromPrefs({ filters: arr } as never).map((x) => x.name)).toEqual(['c', 'd'])
  })

  it('F3b-01: JSON con «__proto__» como clave de prefs no contamina', () => {
    const p = JSON.parse(
      '{"__proto__":{"polluted":1},"filters":[{"name":"a","__proto__":{"polluted":1},"filter":{"mode":"and","conds":[]}}]}',
    )
    fromPrefs(p)
    expect(hasPolluted()).toBe(false)
  })

  it('F3b-01: los borradores devueltos están saneados (sin claves extra)', () => {
    const r = fromPrefs({ filters: [f('a', { mode: 'and', conds: [{ kind: 'type', evil: 1 }], extra: 2 })] as never })
    expect(Object.keys(r[0]!.draft).sort()).toEqual(['conds', 'mode'])
    expect(Object.keys(r[0]!.draft.conds[0]!)).not.toContain('evil')
  })
})

describe('F3b-01 filtros guardados: saveFilter / deleteFilter', () => {
  it('F3b-01: el nombre se recorta, y uno solo de espacios se rechaza', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    expect(saveFilter('   ', draft)).toBe(false)
    expect(saveFilter('', draft)).toBe(false)
    expect(useSavedFilters.getState().list).toHaveLength(0)
    expect(saveFilter('  mi filtro  ', draft)).toBe(true)
    expect(useSavedFilters.getState().list[0]!.name).toBe('mi filtro')
  })

  it('F3b-01: un nombre de 5000 caracteres se guarda recortado a 80', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    expect(saveFilter('z'.repeat(5000), draft)).toBe(true)
    expect(useSavedFilters.getState().list[0]!.name).toHaveLength(MAX_FILTER_NAME)
  })

  it('F3b-01: dos nombres largos que solo difieren pasados los 80 caracteres son el mismo (sustituye, no duplica)', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a'.repeat(80) + '1', draft)
    saveFilter('a'.repeat(80) + '2', draft)
    expect(useSavedFilters.getState().list).toHaveLength(1)
  })

  it('F3b-01: guardar con un nombre existente sustituye y no cuenta para el tope', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a', draft)
    const d2: Draft = { mode: 'or', conds: [] }
    expect(saveFilter('a', d2)).toBe(true)
    expect(useSavedFilters.getState().list).toEqual([{ name: 'a', draft: d2 }])
  })

  it('F3b-01: el tope es 50: el 51.º nuevo se rechaza, pero un existente se puede sustituir con 50', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    for (let i = 0; i < MAX_FILTERS; i++) expect(saveFilter(`f${i}`, draft)).toBe(true)
    expect(saveFilter('nuevo', draft)).toBe(false)
    expect(useSavedFilters.getState().list).toHaveLength(MAX_FILTERS)
    expect(saveFilter('f7', { mode: 'or', conds: [] })).toBe(true)
    expect(useSavedFilters.getState().list).toHaveLength(MAX_FILTERS)
    expect(useSavedFilters.getState().list.find((x) => x.name === 'f7')!.draft.mode).toBe('or')
  })

  it('F3b-01: tras borrar uno con 50 se puede guardar otro', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    for (let i = 0; i < MAX_FILTERS; i++) saveFilter(`f${i}`, draft)
    deleteFilter('f0')
    expect(saveFilter('nuevo', draft)).toBe(true)
  })

  it('F3b-01: un rechazo no escribe preferencias', () => {
    const save = vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    useSavedFilters.setState({ graphId: 'g1', list: Array.from({ length: MAX_FILTERS }, (_, i) => ({ name: `f${i}`, draft })) })
    saveFilter('otro', draft)
    saveFilter('   ', draft)
    expect(save).not.toHaveBeenCalled()
  })

  it('F3b-01: guardar escribe en las preferencias del grafo abierto con el borrador tal cual', () => {
    const save = vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    useSavedFilters.setState({ graphId: 'g1', list: [] })
    saveFilter('a', draft)
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledWith('g1', { filters: [{ name: 'a', filter: draft }] })
  })

  it('F3b-01: sin grafo abierto no se escribe a ningún sitio (no hay graphId que inventar)', () => {
    const save = vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a', draft)
    expect(save).not.toHaveBeenCalled()
  })

  it('F3b-01: borrar un nombre que no existe no cambia la lista, ni lanza', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a', draft)
    expect(() => deleteFilter('nope')).not.toThrow()
    expect(useSavedFilters.getState().list.map((x) => x.name)).toEqual(['a'])
  })

  it('F3b-01: borrar distingue mayúsculas y no recorta (nombre exacto)', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('Abc', draft)
    deleteFilter('abc')
    expect(useSavedFilters.getState().list).toHaveLength(1)
    deleteFilter('Abc')
    expect(useSavedFilters.getState().list).toHaveLength(0)
  })

  it('F3b-01: guardar con nombres «__proto__» y «constructor» funciona y no contamina', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    expect(saveFilter('__proto__', draft)).toBe(true)
    expect(saveFilter('constructor', draft)).toBe(true)
    expect(hasPolluted()).toBe(false)
    deleteFilter('__proto__')
    expect(useSavedFilters.getState().list.map((x) => x.name)).toEqual(['constructor'])
  })

  it('F3b-01: el orden de inserción se conserva y sustituir no cambia la posición', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a', draft)
    saveFilter('b', draft)
    saveFilter('c', draft)
    saveFilter('b', { mode: 'or', conds: [] })
    expect(useSavedFilters.getState().list.map((x) => x.name)).toEqual(['a', 'b', 'c'])
  })

  it('F3b-01: nombres Unicode (emoji, RTL) se guardan sin partir caracteres a la mitad por encima del límite', () => {
    vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    saveFilter('a' + '😀'.repeat(100), draft)
    const n = useSavedFilters.getState().list[0]!.name
    // recortar por unidades UTF-16 puede dejar un sustituto suelto: no debe quedar un surrogate huérfano
    expect(n.length).toBeLessThanOrEqual(MAX_FILTER_NAME)
    expect(/[\uD800-\uDBFF]$/.test(n)).toBe(false)
  })
})
