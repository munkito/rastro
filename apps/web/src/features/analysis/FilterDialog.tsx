import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { SelectInput, TextInput } from '@/ui/Field'
import { BOOKMARKS } from '../graph/bookmarks'
import { typeName } from '../graph/catalog'
import { useGraphStore } from '../graph/store'
import { applyFilter, type FilterAction } from './actions'
import type { FilterError, PropOp } from './filter'
import { newCond, toFilter, transformIds, type CondKind, type Draft, type DraftCond } from './filterDraft'
import { usePanels } from './panels'
import { SavedFilterPicker, SaveFilterRow } from './SavedFilters'

const KINDS: CondKind[] = ['type', 'prop', 'bookmark', 'weight', 'transform', 'provDate']
const OPS: PropOp[] = ['contains', 'eq', 'ne', 'regex', 'gt', 'lt', 'between']

/** Diálogo de filtros (F3a-05): condiciones combinadas con Y/O; el resultado se resalta, se selecciona o aísla. */
export function FilterDialog() {
  const { t, i18n } = useTranslation()
  const open = usePanels((s) => s.filter)
  const set = usePanels((s) => s.set)
  const graph = useGraphStore((s) => s.graph)
  const catalog = useGraphStore((s) => s.types)
  const [draft, setDraft] = useState<Draft>({ mode: 'and', conds: [newCond()] })
  const [error, setError] = useState<FilterError | null>(null)
  const form = useRef<HTMLFormElement>(null)
  // con un error, el foco va al campo que lo tiene (WCAG 3.3.1)
  useEffect(() => {
    if (error) form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [error])

  // opciones a partir de lo que hay en el grafo (se recalculan al cambiar de grafo o al abrir)
  const { types, transforms } = useMemo(() => {
    const ents = [...(useGraphStore.getState().engine?.model.entities.values() ?? [])]
    const ids = [...new Set(ents.map((e) => e.type_id))]
    const label = (id: string) => (catalog[id] ? typeName(catalog[id]!, i18n.language) : id)
    return {
      types: ids.map((id) => ({ id, label: label(id) })).sort((a, b) => a.label.localeCompare(b.label)),
      transforms: transformIds(ents),
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, graph, catalog, i18n.language])

  const patch = (i: number, p: Partial<DraftCond>) => {
    setError(null)
    setDraft((d) => ({ ...d, conds: d.conds.map((c, j) => (j === i ? { ...c, ...p } : c)) }))
  }
  const run = (action: FilterAction) => {
    const r = applyFilter(toFilter(draft), action)
    if (!r.ok) {
      setError(r.error)
      return
    }
    set({ filter: false, note: { code: 'filtered', count: r.count } })
  }
  const errText = (i: number) => (error?.index === i ? t(`analysis.filter.error.${error.code}`) : undefined)
  const firstChoice = (k: CondKind) =>
    k === 'type' ? (types[0]?.id ?? '') : k === 'transform' ? (transforms[0] ?? '') : k === 'bookmark' ? 'red' : ''

  return (
    <Dialog open={open} title={t('analysis.filter.title')} onClose={() => set({ filter: false })}>
      <form
        ref={form}
        className="grid gap-s4"
        onSubmit={(e) => {
          e.preventDefault()
          run('mark')
        }}
      >
        <SavedFilterPicker
          onLoad={(d) => {
            setError(null)
            setDraft(d)
          }}
        />
        <SelectInput
          label={t('analysis.filter.mode')}
          value={draft.mode}
          onChange={(e) => setDraft({ ...draft, mode: e.target.value as Draft['mode'] })}
        >
          <option value="and">{t('analysis.filter.mode_and')}</option>
          <option value="or">{t('analysis.filter.mode_or')}</option>
        </SelectInput>
        <ol className="grid gap-s3">
          {draft.conds.map((c, i) => (
            <li key={i} className="grid gap-s2 rounded-md border border-line p-s3">
              <div className="flex items-end gap-s2">
                <div className="min-w-0 flex-1">
                  <SelectInput
                    label={t('analysis.filter.cond', { n: i + 1 })}
                    value={c.kind}
                    onChange={(e) => patch(i, { ...newCond(e.target.value as CondKind, firstChoice(e.target.value as CondKind)) })}
                  >
                    {KINDS.map((k) => (
                      <option key={k} value={k}>
                        {t(`analysis.filter.kind.${k}`)}
                      </option>
                    ))}
                  </SelectInput>
                </div>
                <Button
                  variant="ghost"
                  aria-label={t('analysis.filter.remove', { n: i + 1 })}
                  title={t('analysis.filter.remove', { n: i + 1 })}
                  disabled={draft.conds.length === 1}
                  onClick={() => setDraft((d) => ({ ...d, conds: d.conds.filter((_, j) => j !== i) }))}
                >
                  <Trash2 size={16} strokeWidth={1.75} aria-hidden />
                </Button>
              </div>
              <CondFields c={c} i={i} patch={patch} types={types} transforms={transforms} error={errText(i)} />
            </li>
          ))}
        </ol>
        <div>
          <Button onClick={() => setDraft((d) => ({ ...d, conds: [...d.conds, newCond('type', types[0]?.id ?? '')] }))}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('analysis.filter.add')}
          </Button>
        </div>
        <SaveFilterRow draft={draft} />
        <div className="flex flex-wrap justify-end gap-s2 border-t border-line pt-s3">
          <Button onClick={() => set({ filter: false })}>{t('common.cancel')}</Button>
          <Button onClick={() => run('isolate')}>{t('analysis.filter.isolate')}</Button>
          <Button onClick={() => run('select')}>{t('analysis.filter.select')}</Button>
          <Button variant="primary" type="submit">
            {t('analysis.filter.mark')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function CondFields({
  c,
  i,
  patch,
  types,
  transforms,
  error,
}: {
  c: DraftCond
  i: number
  patch: (i: number, p: Partial<DraftCond>) => void
  types: { id: string; label: string }[]
  transforms: string[]
  error: string | undefined
}) {
  const { t } = useTranslation()
  const n = i + 1
  switch (c.kind) {
    case 'type':
      return (
        <SelectInput label={t('analysis.filter.type', { n })} value={c.choice} onChange={(e) => patch(i, { choice: e.target.value })}>
          {types.map((x) => (
            <option key={x.id} value={x.id}>
              {x.label}
            </option>
          ))}
        </SelectInput>
      )
    case 'bookmark':
      return (
        <SelectInput label={t('analysis.filter.bookmark', { n })} value={c.choice} onChange={(e) => patch(i, { choice: e.target.value })}>
          {[...BOOKMARKS, 'none'].map((b) => (
            <option key={b} value={b}>
              {t(`graph.bookmark.${b}`)}
            </option>
          ))}
        </SelectInput>
      )
    case 'transform':
      return transforms.length ? (
        <SelectInput label={t('analysis.filter.transform', { n })} value={c.choice} onChange={(e) => patch(i, { choice: e.target.value })}>
          {transforms.map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </SelectInput>
      ) : (
        <p className="text-13 text-ink-2">{t('analysis.filter.no_transforms')}</p>
      )
    case 'weight':
      return (
        <div className="grid grid-cols-2 gap-s2">
          <TextInput
            label={t('analysis.filter.min', { n })}
            inputMode="decimal"
            value={c.value}
            error={error}
            onChange={(e) => patch(i, { value: e.target.value })}
          />
          <TextInput
            label={t('analysis.filter.max', { n })}
            inputMode="decimal"
            value={c.value2}
            onChange={(e) => patch(i, { value2: e.target.value })}
          />
        </div>
      )
    case 'provDate':
      return (
        <div className="grid grid-cols-2 gap-s2">
          <TextInput
            label={t('analysis.filter.from', { n })}
            type="date"
            value={c.value}
            error={error}
            onChange={(e) => patch(i, { value: e.target.value })}
          />
          <TextInput
            label={t('analysis.filter.to', { n })}
            type="date"
            value={c.value2}
            onChange={(e) => patch(i, { value2: e.target.value })}
          />
        </div>
      )
    case 'prop':
      return (
        <div className="grid gap-s2 sm:grid-cols-2">
          <TextInput
            label={t('analysis.filter.prop', { n })}
            hint={t('analysis.filter.prop_hint')}
            value={c.name}
            onChange={(e) => patch(i, { name: e.target.value })}
          />
          <SelectInput label={t('analysis.filter.op', { n })} value={c.op} onChange={(e) => patch(i, { op: e.target.value as PropOp })}>
            {OPS.map((o) => (
              <option key={o} value={o}>
                {t(`analysis.filter.ops.${o}`)}
              </option>
            ))}
          </SelectInput>
          <TextInput
            label={t('analysis.filter.value', { n })}
            value={c.value}
            error={error}
            maxLength={c.op === 'regex' ? 1000 : undefined}
            onChange={(e) => patch(i, { value: e.target.value })}
          />
          {c.op === 'between' && (
            <TextInput label={t('analysis.filter.value2', { n })} value={c.value2} onChange={(e) => patch(i, { value2: e.target.value })} />
          )}
        </div>
      )
  }
}
