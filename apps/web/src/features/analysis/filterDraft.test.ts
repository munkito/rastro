import { describe, expect, it } from 'vitest'
import { compileFilter } from './filter'
import { newCond, toFilter, transformIds } from './filterDraft'

describe('del diálogo al filtro (F3a-05)', () => {
  it('convierte cada condición y deja que el compilador explique los números malos', () => {
    const f = toFilter({
      mode: 'or',
      conds: [
        newCond('type', 'rastro.Domain'),
        { ...newCond('bookmark'), choice: 'none' },
        { ...newCond('weight'), value: '2,5', value2: '' },
        { ...newCond('prop'), name: ' ', op: 'between', value: '1', value2: '3' },
        { ...newCond('provDate'), value: '2026-01-01', value2: '' },
      ],
    })
    expect(f.conds).toEqual([
      { kind: 'type', types: ['rastro.Domain'] },
      { kind: 'bookmark', colors: [null] },
      { kind: 'weight', min: 2.5 },
      { kind: 'prop', name: 'value', op: 'between', value: '1', value2: '3' },
      { kind: 'provDate', from: '2026-01-01' },
    ])
    const bad = toFilter({ mode: 'and', conds: [{ ...newCond('weight'), value: 'abc' }] })
    expect(compileFilter(bad)).toEqual({ ok: false, error: { index: 0, code: 'number_invalid' } })
  })
  it('lista los transforms de la procedencia sin repetir y sin romperse con basura', () => {
    expect(transformIds([{ provenance: [{ transform_id: 'b' }, { transform_id: 'a' }, null, 3, { x: 1 }] }, { provenance: [{ transform_id: 'a' }] }, {}])).toEqual(['a', 'b'])
  })
})
