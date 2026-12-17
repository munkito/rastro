import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { BOOKMARK_COLORS, BOOKMARKS } from '../bookmarks'
import { cn } from '@/ui/cn'
import { useDraft } from './useDraft'

/** Los 7 valores de bookmark (ninguno + 6 colores) como grupo de radio con flechas (roving tabindex). */
export function BookmarkPicker({
  value,
  disabled,
  onChange,
}: {
  /** `undefined`: valores distintos en una selección múltiple. */
  value: string | null | undefined
  disabled: boolean
  onChange: (v: string | null) => void
}) {
  const { t } = useTranslation()
  const all: (string | null)[] = [null, ...BOOKMARKS]
  const cur = value === undefined ? -1 : all.indexOf(value)
  const label = useId()
  const onKey = (e: React.KeyboardEvent) => {
    e.stopPropagation()
    const d = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!d || disabled) return
    e.preventDefault()
    const next = all[(Math.max(cur, 0) + d + all.length) % all.length] ?? null
    onChange(next)
    const group = e.currentTarget as HTMLElement
    queueMicrotask(() => group.querySelector<HTMLElement>('[aria-checked="true"]')?.focus())
  }
  return (
    <div>
      <p id={label} className="mb-s1 text-13 font-medium">
        {t('graph.detail.bookmark')}
        {value === undefined && <span className="ml-s2 font-normal text-ink-2">{t('graph.detail.mixed')}</span>}
      </p>
      <div role="radiogroup" aria-labelledby={label} onKeyDown={onKey} className="flex flex-wrap gap-s1">
        {all.map((b, i) => {
          const checked = i === cur
          const name = t(`graph.bookmark.${b ?? 'none'}`)
          return (
            <button
              key={b ?? 'none'}
              type="button"
              role="radio"
              aria-checked={checked}
              aria-label={name}
              title={name}
              disabled={disabled}
              tabIndex={checked || (cur < 0 && i === 0) ? 0 : -1}
              onClick={() => onChange(b)}
              className={cn(
                'inline-flex size-11 items-center justify-center rounded-full border-2 disabled:opacity-50 pointer-fine:size-8',
                checked ? 'border-accent' : 'border-line-strong',
              )}
            >
              <span
                aria-hidden
                className="block size-4 rounded-full border border-line-strong"
                style={b ? { background: BOOKMARK_COLORS[b as keyof typeof BOOKMARK_COLORS], borderColor: 'transparent' } : undefined}
              />
            </button>
          )
        })}
      </div>
    </div>
  )
}

/** Peso de 0 a 100: control deslizante y número, sincronizados; se guarda al soltar o salir. */
export function WeightField({
  value,
  disabled,
  onChange,
}: {
  value: number | undefined
  disabled: boolean
  onChange: (v: number) => void
}) {
  const { t } = useTranslation()
  const id = useId()
  const [draft, setDraft] = useDraft(value ?? 0)
  const commit = () => {
    const v = Math.min(100, Math.max(0, Math.round(Number.isFinite(draft) ? draft : 0)))
    setDraft(v)
    if (v !== value) onChange(v)
  }
  return (
    <div className="grid gap-s1">
      <label htmlFor={id} className="text-13 font-medium">
        {t('graph.detail.weight')}
        {value === undefined && <span className="ml-s2 font-normal text-ink-2">{t('graph.detail.mixed')}</span>}
      </label>
      <div className="flex items-center gap-s2">
        <input
          type="range"
          min={0}
          max={100}
          value={draft}
          disabled={disabled}
          aria-label={t('graph.detail.weight')}
          onChange={(e) => setDraft(Number(e.target.value))}
          onPointerUp={commit}
          onKeyUp={commit}
          onBlur={commit}
          onKeyDown={(e) => e.stopPropagation()}
          className="h-11 min-w-0 flex-1 accent-[var(--accent)] pointer-fine:h-5"
        />
        <input
          id={id}
          type="number"
          min={0}
          max={100}
          value={draft}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value === '' ? 0 : Number(e.target.value))}
          onBlur={commit}
          onKeyDown={(e) => {
            e.stopPropagation()
            if (e.key === 'Enter') commit()
          }}
          className="h-11 w-16 rounded-sm border border-line-strong bg-panel px-s2 text-14 font-mono pointer-fine:h-8"
        />
      </div>
    </div>
  )
}
