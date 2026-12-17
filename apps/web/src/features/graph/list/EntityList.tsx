import { useEffect, useMemo, useRef, useState } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import { ArrowDown, ArrowUp, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/ui/cn'
import { BOOKMARKS, bookmarkColor } from '../bookmarks'
import { typeName } from '../catalog'
import { useGraphStore } from '../store'
import { COLUMNS, filterRows, makeRow, sortRows } from './rows'
import type { ColId, Filters, Row, Sort } from './rows'

export const ROW_H = 28
/** En pantallas estrechas (táctil) filas y cabecera crecen a 44 px, el mínimo de un objetivo táctil. */
const ROW_H_NARROW = 44
const HEAD_H = 72
const HEAD_H_NARROW = 96
const NARROW = '(max-width: 1023px)'

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => window.matchMedia?.(NARROW).matches ?? false)
  useEffect(() => {
    const m = window.matchMedia?.(NARROW)
    if (!m) return
    const on = () => setNarrow(m.matches)
    m.addEventListener('change', on)
    return () => m.removeEventListener('change', on)
  }, [])
  return narrow
}
const GRID = 'grid grid-cols-[11rem_minmax(12rem,1fr)_8rem_5rem_9.5rem_8rem]'


/**
 * Vista de lista (F1-15): las entidades del grafo, o solo las seleccionadas, en una tabla
 * virtualizada (solo se pintan las filas visibles, de modo que 50.000 no pesan más que 50).
 * Se ordena con el botón de cada columna y se filtra con el campo de debajo. Un clic en una fila
 * la selecciona y centra el lienzo en ella.
 */
export function EntityList({ focusOn, onClose }: { focusOn: (ids: string[]) => void; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  const engine = useGraphStore((s) => s.engine)
  const types = useGraphStore((s) => s.types)
  const selection = useGraphStore((s) => s.selection)
  const rev = useGraphStore((s) => s.rev)
  const [onlySel, setOnlySel] = useState(false)
  const [sort, setSort] = useState<Sort | null>(null)
  const [filters, setFilters] = useState<Filters>({})
  const [active, setActive] = useState(0)
  const narrow = useNarrow()
  const ROW = narrow ? ROW_H_NARROW : ROW_H
  const HEAD = narrow ? HEAD_H_NARROW : HEAD_H
  const cell = narrow ? 'truncate px-s2 leading-[44px]' : 'truncate px-s2 leading-[28px]'
  const scroller = useRef<HTMLDivElement>(null)
  const cache = useRef<{ types: unknown; lang: string; map: WeakMap<object, Row> } | null>(null)

  // La fila de una entidad se reutiliza mientras la entidad (inmutable) no cambie.
  const all = useMemo(() => {
    void rev
    if (!engine) return []
    if (!cache.current || cache.current.types !== types || cache.current.lang !== i18n.language) {
      cache.current = { types, lang: i18n.language, map: new WeakMap() }
    }
    const map = cache.current.map
    const label = (id: string) => (types[id] ? typeName(types[id]!, i18n.language) : id)
    const row = (e: Row['entity']) => {
      let r = map.get(e)
      if (!r) map.set(e, (r = makeRow(e, label(e.type_id))))
      return r
    }
    const src = onlySel
      ? selection.map((id) => engine.model.entities.get(id)).filter((e) => e !== undefined)
      : engine.model.entities.values()
    return Array.from(src, row)
  }, [engine, rev, types, i18n.language, onlySel, selection])
  const rows = useMemo(() => sortRows(filterRows(all, filters), sort), [all, filters, sort])
  const selected = useMemo(() => new Set(selection), [selection])

  const v = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => ROW,
    overscan: 8,
    scrollMargin: HEAD,
    getItemKey: (i) => rows[i]?.id ?? i,
  })
  const date = useMemo(() => new Intl.DateTimeFormat(i18n.language, { dateStyle: 'short', timeStyle: 'short' }), [i18n.language])
  const cur = Math.min(active, Math.max(rows.length - 1, 0))

  const pick = (i: number, additive: boolean) => {
    const r = rows[i]
    if (!r) return
    setActive(i)
    useGraphStore.getState().select([r.id], additive ? 'toggle' : 'replace')
    focusOn([r.id])
  }
  const move = (i: number) => {
    const n = Math.min(Math.max(i, 0), rows.length - 1)
    setActive(n)
    v.scrollToIndex(n)
  }
  const onKey = (e: React.KeyboardEvent) => {
    if (e.target !== e.currentTarget) return
    const page = Math.max(1, Math.floor((scroller.current?.clientHeight ?? 280) / ROW) - 2)
    const next: Record<string, number> = {
      ArrowDown: cur + 1, ArrowUp: cur - 1, Home: 0, End: rows.length - 1, PageDown: cur + page, PageUp: cur - page,
    }
    if (e.key in next) move(next[e.key]!)
    else if (e.key === 'Enter' || e.key === ' ') pick(cur, e.ctrlKey || e.metaKey)
    else return
    e.preventDefault()
    e.stopPropagation()
  }
  const toggleSort = (col: ColId) =>
    setSort((s) => (s?.col !== col ? { col, dir: 'asc' } : s.dir === 'asc' ? { col, dir: 'desc' } : null))
  const setFilter = (col: ColId, value: string) => setFilters((f) => ({ ...f, [col]: value }))
  const label = (c: ColId) => t(`graph.list.col.${c}`)
  const activeId = rows[cur] ? `row-${rows[cur]!.id}` : undefined

  return (
    <section aria-label={t('graph.list.title')} className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-s3 border-b border-line bg-panel-2 px-s3 py-s1">
        <h2 className="text-14 font-semibold">{t('graph.list.title')}</h2>
        <label className="flex min-h-[44px] items-center gap-s1 text-13 pointer-fine:min-h-0">
          <input type="checkbox" checked={onlySel} onChange={(e) => setOnlySel(e.target.checked)} className="size-4 accent-[var(--accent)]" />
          {t('graph.list.only_selected')}
        </label>
        <p role="status" className="ml-auto text-13 text-ink-2">
          {t('graph.list.count', { shown: rows.length, total: all.length })}
        </p>
        <button
          type="button"
          aria-label={t('graph.list.close')}
          title={t('graph.list.close')}
          onClick={onClose}
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-panel pointer-fine:size-8"
        >
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      <div
        ref={scroller}
        role="grid"
        tabIndex={0}
        aria-label={t('graph.list.grid')}
        aria-rowcount={rows.length + 2}
        aria-colcount={COLUMNS.length}
        aria-multiselectable
        aria-activedescendant={activeId}
        onKeyDown={onKey}
        className="relative min-h-0 flex-1 overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
      >
        <div className="min-w-[56rem]">
          <div className="sticky top-0 z-10 bg-panel" style={{ height: HEAD }}>
            <div role="row" aria-rowindex={1} className={cn(GRID, 'h-11 border-b border-line bg-panel-2 text-13 font-medium pointer-fine:h-8')}>
              {COLUMNS.map((c) => (
                <div key={c} role="columnheader" aria-sort={sort?.col === c ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button
                    type="button"
                    onClick={() => toggleSort(c)}
                    className="flex h-11 w-full items-center gap-s1 px-s2 text-left hover:bg-panel pointer-fine:h-8"
                  >
                    {label(c)}
                    {sort?.col === c && (sort.dir === 'asc' ? <ArrowUp size={14} aria-hidden /> : <ArrowDown size={14} aria-hidden />)}
                  </button>
                </div>
              ))}
            </div>
            <div role="row" aria-rowindex={2} className={cn(GRID, 'h-[52px] items-center border-b border-line pointer-fine:h-10')}>
              {COLUMNS.map((c) => (
                <div key={c} role="gridcell" className="px-s1">
                  <FilterInput col={c} value={filters[c] ?? ''} label={t('graph.list.filter', { col: label(c) })} onChange={(x) => setFilter(c, x)} />
                </div>
              ))}
            </div>
          </div>
          <div role="rowgroup" className="relative" style={{ height: v.getTotalSize() - HEAD }}>
            {v.getVirtualItems().map((it) => {
              const r = rows[it.index]!
              const e = r.entity
              const sel = selected.has(r.id)
              return (
                <div
                  key={it.key}
                  id={`row-${r.id}`}
                  role="row"
                  aria-rowindex={it.index + 3}
                  aria-selected={sel}
                  onClick={(ev) => pick(it.index, ev.ctrlKey || ev.metaKey)}
                  style={{ transform: `translateY(${it.start - HEAD}px)`, height: ROW }}
                  className={cn(
                    GRID, 'absolute left-0 top-0 w-full cursor-pointer border-b border-line/50 text-14',
                    sel ? 'bg-accent/15' : it.index % 2 ? 'bg-panel-2/40' : '',
                    it.index === cur && 'outline outline-2 -outline-offset-2 outline-accent',
                  )}
                >
                  <div role="gridcell" className={cell}>{r.type}</div>
                  <div role="gridcell" className={cn(cell, 'font-mono', e.provisional && 'opacity-60')}>{e.value}</div>
                  <div role="gridcell" className={cn(cell, 'flex items-center gap-s1')}>
                    {e.bookmark ? (
                      <>
                        <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: bookmarkColor(e.bookmark) }} />
                        {t(`graph.bookmark.${e.bookmark}`)}
                      </>
                    ) : (
                      <span className="text-ink-2">{t('common.none')}</span>
                    )}
                  </div>
                  <div role="gridcell" className={cn(cell, 'font-mono')}>{e.weight}</div>
                  <div role="gridcell" className={cell}>{e.created_at ? date.format(new Date(e.created_at)) : t('common.none')}</div>
                  <div role="gridcell" className={cell}>{e.created_by ?? t('common.none')}</div>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    </section>
  )
}

function FilterInput({ col, value, label, onChange }: { col: ColId; value: string; label: string; onChange: (v: string) => void }) {
  const { t } = useTranslation()
  const cls = 'h-11 w-full rounded-sm border border-line-strong bg-panel px-s1 text-13 text-ink pointer-fine:h-7'
  if (col === 'bookmark') {
    return (
      <select aria-label={label} value={value || 'any'} onChange={(e) => onChange(e.target.value)} className={cls}>
        <option value="any">{t('graph.list.any')}</option>
        <option value="none">{t('graph.bookmark.none')}</option>
        {BOOKMARKS.map((b) => (
          <option key={b} value={b}>
            {t(`graph.bookmark.${b}`)}
          </option>
        ))}
      </select>
    )
  }
  return (
    <input
      type={col === 'weight' ? 'number' : 'search'}
      min={col === 'weight' ? 0 : undefined}
      max={col === 'weight' ? 100 : undefined}
      aria-label={label}
      placeholder={col === 'weight' ? t('graph.list.min') : undefined}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={cn(cls, col === 'value' && 'font-mono')}
    />
  )
}
