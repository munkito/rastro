import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { FocusEvent as ReactFocusEvent, KeyboardEvent as ReactKeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import { Footprints, Lock, Play, RotateCw, Search, ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '@/features/graph/store'
import { MachineMenuSection } from '@/features/machines/MachineMenuSection'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { LIMITS, listTransforms } from './api'
import type { Limit, TransformInfo } from './api'
import { RemoteChip } from './RemoteChip'
import { runErrorText } from './runError'
import { useRuns } from './runs'

const MENU_W = 352
const MARGIN = 8

/** Entidades de `ids` a las que aplica el transform (por tipo, con herencia). */
export function targetsOf(t: TransformInfo, ids: string[], typeOf: (id: string) => string | undefined): string[] {
  return ids.filter((id) => t.applies_to.includes(typeOf(id) ?? ''))
}

/** Heredado: no declara ninguno de los tipos seleccionados, solo un tipo base suyo. */
export const isInherited = (t: TransformInfo) => t.applies_to.every((ty) => !t.inputs.includes(ty))

/** Hoy no queda cuota diaria para el transform. */
export const quotaSpent = (t: TransformInfo) => t.quota.daily !== null && t.quota.used.day >= t.quota.daily

/** Agrupa por set, en orden alfabético, filtrando por el texto buscado. */
export function groupBySet(list: TransformInfo[], query: string): [string, TransformInfo[]][] {
  const q = query.trim().toLowerCase()
  const hit = (t: TransformInfo) => !q || [t.display_name, t.id, t.set, t.source].some((s) => s.toLowerCase().includes(q))
  const groups = new Map<string, TransformInfo[]>()
  for (const t of list.filter(hit)) groups.set(t.set, [...(groups.get(t.set) ?? []), t])
  return [...groups.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([s, ts]) => [s, ts.sort((a, b) => a.display_name.localeCompare(b.display_name))])
}

/** Menú contextual de transforms (F2-03, DESIGN_SYSTEM §7). */
export function TransformMenu() {
  const menu = useRuns((s) => s.menu)
  if (!menu) return null
  return createPortal(<MenuBody key={`${menu.x},${menu.y},${menu.ids.join()}`} />, document.body)
}

function MenuBody() {
  const { t, i18n } = useTranslation()
  const menu = useRuns((s) => s.menu)!
  const ref = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState<Limit>(12)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [pos, setPos] = useState({ left: menu.x, top: menu.y })
  const [active, setActive] = useState<string | null>(null)
  const width = Math.min(MENU_W, window.innerWidth - 2 * MARGIN)
  const model = useGraphStore.getState().engine?.model
  const typeOf = (id: string) => model?.entities.get(id)?.type_id
  const types = useMemo(() => [...new Set(menu.ids.map((id) => model?.entities.get(id)?.type_id).filter(Boolean) as string[])].sort(), [menu.ids, model])
  const q = useQuery({ queryKey: ['transforms', types], queryFn: () => listTransforms(types), enabled: types.length > 0 })
  const loading = types.length > 0 && q.isLoading
  const groups = groupBySet(q.data ?? [], query)
  // tabindex itinerante: un solo elemento del menú entra en el orden de tabulación
  const keys = groups.flatMap(([set, list]) => [...(list.length > 1 ? [`set:${set}`] : []), ...list.map((x) => x.id)])
  const current = active && keys.includes(active) ? active : keys[0]
  const close = () => useRuns.getState().closeMenu()

  // no se sale de la ventana: se abre hacia arriba o a la izquierda si hace falta
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const h = el.offsetHeight
    setPos({
      left: Math.max(MARGIN, Math.min(menu.x, window.innerWidth - width - MARGIN)),
      top: Math.max(MARGIN, menu.y + h + MARGIN > window.innerHeight ? menu.y - h : menu.y),
    })
  }, [menu.x, menu.y, q.data, width])

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    ref.current?.querySelector<HTMLInputElement>('input[type=search]')?.focus()
    const outside = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) close()
    }
    // Escape cierra aunque el foco no esté dentro (p. ej. tras un rechazo)
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      e.preventDefault()
      close()
    }
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('keydown', escape, true)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('keydown', escape, true)
      previous?.focus({ preventScroll: true })
    }
  }, [])

  const launch = async (all: TransformInfo[]) => {
    if (busy) return
    const list = all.filter((x) => !quotaSpent(x))
    if (!list.length) return
    setError(null)
    setBusy(true)
    const errors: string[] = []
    for (const tr of list) {
      const ids = targetsOf(tr, menu.ids, typeOf)
      if (!ids.length) continue
      if (tr.disclaimer && !tr.disclaimer_accepted) {
        // el aviso se acepta en un diálogo; con «Ejecutar todos» se pide al final, de uno en uno
        if (list.length === 1) return useRuns.getState().askDisclaimer({ t: tr, ids, limit })
        errors.push(t('transforms.needs_disclaimer', { name: tr.display_name }))
        continue
      }
      try {
        await useRuns.getState().run(tr, ids, limit)
      } catch (e) {
        errors.push(`${tr.display_name}: ${runErrorText(t, e)}`)
      }
    }
    setBusy(false)
    if (errors.length) setError(errors.join('\n'))
    else close()
  }

  // el foco sale del menú (Tab): se cierra para que no quede huérfano
  const onBlur = (e: ReactFocusEvent) => {
    const next = e.relatedTarget as Node | null
    if (next && !ref.current?.contains(next)) close()
  }

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])
    if (!items.length) return
    e.preventDefault()
    const i = items.indexOf(document.activeElement as HTMLElement)
    const next =
      e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length
    items[next]!.focus()
  }

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label={t('transforms.menu_title', { count: menu.ids.length })}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
      onFocus={(e) => {
        const k = (e.target as HTMLElement).dataset.key
        if (k) setActive(k)
      }}
      onContextMenu={(e) => e.preventDefault()}
      style={{ left: pos.left, top: pos.top, width }}
      className="fixed z-40 flex max-h-[min(32rem,calc(100dvh-1rem))] flex-col rounded-md border border-line bg-panel text-14 shadow-float"
    >
      <div className="flex items-center gap-s2 border-b border-line px-s3 py-s2">
        <Search size={16} strokeWidth={1.75} aria-hidden className="shrink-0 text-ink-2" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('transforms.search')}
          aria-label={t('transforms.search')}
          className="min-h-[44px] min-w-0 flex-1 rounded-sm bg-transparent px-s1 placeholder:text-ink-2 focus-visible:outline-offset-0 pointer-fine:h-8 pointer-fine:min-h-0"
        />
      </div>
      <div role="menu" aria-label={t('transforms.menu_title', { count: menu.ids.length })} aria-busy={loading || busy} className="min-h-0 flex-1 overflow-y-auto py-s1">
        <MachineMenuSection ids={menu.ids} query={query} />
        {loading && <p className="px-s3 py-s2 text-ink-2">{t('transforms.loading')}</p>}
        {q.isError && (
          <div role="alert" className="m-s2 flex flex-col items-start gap-s2">
            <Alert className="w-full text-13">{t('transforms.errors.list')}</Alert>
            <Button variant="secondary" onClick={() => void q.refetch()}>
              <RotateCw size={16} strokeWidth={1.75} aria-hidden />
              {t('transforms.retry')}
            </Button>
          </div>
        )}
        {(q.data || !types.length) && !groups.length && <p className="px-s3 py-s2 text-ink-2">{t(query ? 'transforms.no_match' : 'transforms.none')}</p>}
        {groups.map(([set, list]) => (
          <div key={set} role="group" aria-label={set} className="py-s1">
            <div className="flex items-center justify-between gap-s2 px-s3 py-s1">
              <span className="truncate font-mono text-12 text-ink-2">{set}</span>
              {list.length > 1 && (
                <button
                  type="button"
                  role="menuitem"
                  data-key={`set:${set}`}
                  tabIndex={current === `set:${set}` ? 0 : -1}
                  aria-disabled={busy || undefined}
                  onClick={() => void launch(list)}
                  className="inline-flex min-h-[44px] shrink-0 items-center gap-s1 rounded-sm px-s2 text-12 text-accent hover:bg-panel-2 focus-visible:outline-offset-[-2px] aria-disabled:opacity-50 pointer-fine:min-h-0 pointer-fine:py-px"
                >
                  <Play size={12} strokeWidth={1.75} aria-hidden />
                  {t('transforms.run_all', { count: list.length })}
                </button>
              )}
            </div>
            {list.map((tr) => (
              <Item key={tr.id} tr={tr} busy={busy} tabbable={current === tr.id} count={targetsOf(tr, menu.ids, typeOf).length} total={menu.ids.length} onRun={() => void launch([tr])} />
            ))}
          </div>
        ))}
      </div>
      {error && (
        <Alert className="mx-s2 mb-s2 max-h-32 overflow-y-auto whitespace-pre-line text-13">{error}</Alert>
      )}
      <label className="flex items-center justify-between gap-s2 border-t border-line px-s3 py-s2 text-13">
        <span className="text-ink-2">{t('transforms.limit')}</span>
        <select
          value={limit}
          onChange={(e) => setLimit(Number(e.target.value) as Limit)}
          className="min-h-[44px] rounded-sm border border-line-strong bg-panel px-s2 font-mono pointer-fine:h-8 pointer-fine:min-h-0"
        >
          {LIMITS.map((l) => (
            <option key={l} value={l}>
              {l.toLocaleString(i18n.language)}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}

interface ItemProps {
  tr: TransformInfo
  busy: boolean
  tabbable: boolean
  count: number
  total: number
  onRun: () => void
}

function Item({ tr, busy, tabbable, count, total, onRun }: ItemProps) {
  const { t } = useTranslation()
  const descId = useId()
  const { daily, used } = tr.quota
  const spent = quotaSpent(tr)
  return (
    <button
      type="button"
      role="menuitem"
      data-key={tr.id}
      tabIndex={tabbable ? 0 : -1}
      aria-disabled={busy || spent || undefined}
      aria-describedby={tr.description ? descId : undefined}
      onClick={onRun}
      className={cn(
        'group flex min-h-[44px] w-full items-center gap-s2 px-s3 py-s1 text-left hover:bg-panel-2 focus-visible:bg-panel-2 focus-visible:outline-offset-[-2px] aria-disabled:opacity-50 pointer-fine:min-h-8',
      )}
    >
      <span className="min-w-0 flex-1">
        <span className="block truncate">{tr.display_name}</span>
        <span className="block truncate text-12 text-ink-2">
          {tr.source}
          {count < total && ` · ${t('transforms.applies_to', { count, total })}`}
          {daily !== null && !spent && ` · ${t('transforms.quota_left', { left: Math.max(0, daily - used.day), daily })}`}
        </span>
        {spent && <span className="block text-12 text-warn">{t('transforms.quota_exhausted')}</span>}
        {tr.description && (
          <span id={descId} className="hidden text-12 text-ink-2 group-hover:block group-focus-visible:block">
            {tr.description}
          </span>
        )}
      </span>
      {tr.active && (
        <span className="inline-flex shrink-0 items-center gap-s1 rounded-sm border border-line px-s1 text-12 text-warn" title={t('transforms.active')}>
          <Footprints size={14} strokeWidth={1.75} aria-hidden />
          <span aria-hidden>{t('transforms.active_chip')}</span>
          <span className="sr-only">{t('transforms.active')}</span>
        </span>
      )}
      {tr.remote && <RemoteChip server={tr.server} />}
      {isInherited(tr) && <span className="shrink-0 rounded-sm border border-line px-s1 text-12 text-ink-2">{t('transforms.inherited')}</span>}
      {tr.requires_api_key && (
        <span className="shrink-0 text-ink-2" title={t('transforms.needs_key')}>
          <Lock size={16} strokeWidth={1.75} aria-hidden />
          <span className="sr-only">{t('transforms.needs_key')}</span>
        </span>
      )}
      {tr.personal_data && (
        <span className="shrink-0 text-warn" title={t('transforms.personal_data')}>
          <ShieldAlert size={16} strokeWidth={1.75} aria-hidden />
          <span className="sr-only">{t('transforms.personal_data')}</span>
        </span>
      )}
    </button>
  )
}
