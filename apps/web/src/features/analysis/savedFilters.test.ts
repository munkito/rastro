import { afterEach, describe, expect, it, vi } from 'vitest'
import * as prefs from '../viewlets/prefs'
import { newCond } from './filterDraft'
import { deleteFilter, fromPrefs, MAX_FILTERS, sanitizeDraft, saveFilter, useSavedFilters } from './savedFilters'

const draft = { mode: 'and' as const, conds: [newCond('type', 'rastro.Domain')] }
afterEach(() => {
  useSavedFilters.setState({ graphId: null, list: [] })
  vi.restoreAllMocks()
})

describe('filtros guardados', () => {
  it('lo que vuelve del servidor se revisa: lo raro se descarta y los campos se completan', () => {
    expect(sanitizeDraft(null)).toBeNull()
    expect(sanitizeDraft({ mode: 'xor', conds: [] })).toBeNull()
    expect(sanitizeDraft({ mode: 'and', conds: [{ kind: 'eval' }] })).toBeNull()
    expect(sanitizeDraft({ mode: 'or', conds: [{ kind: 'prop', op: '<script>', value: 7 }] })).toEqual({
      mode: 'or',
      conds: [{ kind: 'prop', choice: '', name: 'value', op: 'contains', value: '', value2: '' }],
    })
    expect(
      fromPrefs({
        filters: [
          { name: ' A ', filter: draft },
          { name: 'A', filter: draft },
          { name: '', filter: draft },
          { name: 'B', filter: 3 },
        ],
      }),
    ).toEqual([{ name: 'A', draft }])
  })

  it('guardar con el mismo nombre sustituye; se guarda en las preferencias; como mucho 50', () => {
    const save = vi.spyOn(prefs, 'savePrefs').mockImplementation(() => undefined)
    useSavedFilters.setState({ graphId: 'g1' })
    expect(saveFilter('Dominios', draft)).toBe(true)
    expect(saveFilter('Dominios', { ...draft, mode: 'or' })).toBe(true)
    expect(useSavedFilters.getState().list).toEqual([{ name: 'Dominios', draft: { ...draft, mode: 'or' } }])
    expect(save).toHaveBeenLastCalledWith('g1', { filters: [{ name: 'Dominios', filter: { ...draft, mode: 'or' } }] })
    for (let i = 1; i < MAX_FILTERS; i++) saveFilter(`f${i}`, draft)
    expect(saveFilter('uno más', draft)).toBe(false)
    expect(saveFilter('   ', draft)).toBe(false)
    deleteFilter('Dominios')
    expect(useSavedFilters.getState().list).toHaveLength(MAX_FILTERS - 1)
  })
})
