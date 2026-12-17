import { useMemo, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { ENTITY_CATEGORIES } from '@/lib/catalog.generated'
import type { EntityType } from '@/lib/catalog.generated'
import { CATEGORY_COLORS, typeName } from './catalog'

export const DRAG_MIME = 'application/x-rastro-type'

/** Paleta de tipos por categoría con buscador (F1-05). Arrastrar crea; Intro o doble clic crea en el centro. */
export function Palette({
  types,
  disabled,
  onCreate,
  onClose,
}: {
  types: EntityType[]
  disabled: boolean
  onCreate: (typeId: string) => void
  /** Solo en pantallas estrechas, donde la paleta es una hoja: botón para cerrarla. */
  onClose?: () => void
}) {
  const { t, i18n } = useTranslation()
  const [q, setQ] = useState('')
  const list = useRef<HTMLDivElement>(null)
  // tabindex itinerante: un solo tab stop en toda la lista; las flechas mueven el foco entre tipos
  const [stop, setStop] = useState<EntityType['id'] | null>(null)
  const lang = i18n.language
  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const hit = (x: EntityType) =>
      !needle ||
      [x.display_name, x.display_name_en, x.id, x.sample_value].some((s) => s.toLowerCase().includes(needle))
    return ENTITY_CATEGORIES.map((c) => ({
      category: c,
      items: types
        .filter((x) => x.category === c && hit(x))
        .sort((a, b) => typeName(a, lang).localeCompare(typeName(b, lang), lang)),
    })).filter((g) => g.items.length)
  }, [types, q, lang])
  const flat = useMemo(() => groups.flatMap((g) => g.items.map((x) => x.id)), [groups])
  const tabId = stop && flat.includes(stop) ? stop : flat[0]
  const moveFocus = (from: EntityType['id'], key: string): boolean => {
    const i = flat.indexOf(from)
    const to = key === 'ArrowDown' ? i + 1 : key === 'ArrowUp' ? i - 1 : key === 'Home' ? 0 : key === 'End' ? flat.length - 1 : -2
    if (to === -2 || to < 0 || to >= flat.length) return to !== -2
    setStop(flat[to]!)
    list.current?.querySelector<HTMLElement>(`[data-pal="${flat[to]}"]`)?.focus()
    return true
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="border-b border-line bg-panel-2 px-s3 py-s2">
        <div className="mb-s2 flex items-center justify-between gap-s2">
          <h2 className="text-14 font-semibold">{t('graph.palette.title')}</h2>
          {onClose && (
            <button
              type="button"
              aria-label={t('graph.palette.close')}
              title={t('graph.palette.close')}
              onClick={onClose}
              className="inline-flex size-11 items-center justify-center rounded-md hover:bg-panel min-[1200px]:hidden"
            >
              <X size={16} strokeWidth={1.75} aria-hidden />
            </button>
          )}
        </div>
        <label className="sr-only" htmlFor="palette-search">
          {t('graph.palette.search')}
        </label>
        <input
          id="palette-search"
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t('graph.palette.search')}
          className="h-11 w-full rounded-sm border border-line-strong bg-panel px-s2 text-14 text-ink placeholder:text-ink-2 pointer-fine:h-8"
        />
        <p className="mt-s1 text-12 text-ink-2">{t('graph.palette.hint')}</p>
      </div>
      <div ref={list} className="min-h-0 flex-1 overflow-y-auto p-s2">
        {groups.length === 0 && <p className="p-s2 text-ink-2">{t('graph.palette.empty')}</p>}
        {groups.map((g) => (
          <div key={g.category} role="group" aria-labelledby={`pal-${g.category}`} className="mb-s3">
            <h3 id={`pal-${g.category}`} className="mb-s1 flex items-center gap-s2 px-s1 text-13 font-semibold text-ink-2">
              <span aria-hidden className="inline-block size-2.5 rounded-full" style={{ background: CATEGORY_COLORS[g.category] }} />
              {t(`graph.category.${g.category}`)}
            </h3>
            <ul>
              {g.items.map((x) => (
                <li key={x.id}>
                  <button
                    type="button"
                    data-pal={x.id}
                    tabIndex={x.id === tabId ? 0 : -1}
                    onFocus={() => setStop(x.id)}
                    draggable={!disabled}
                    disabled={disabled}
                    title={t('graph.palette.item', { name: typeName(x, lang), sample: x.sample_value })}
                    onDragStart={(e) => {
                      e.dataTransfer.setData(DRAG_MIME, x.id)
                      e.dataTransfer.effectAllowed = 'copy'
                    }}
                    onDoubleClick={() => onCreate(x.id)}
                    onKeyDown={(e) => {
                      if (moveFocus(x.id, e.key)) {
                        e.preventDefault()
                        return
                      }
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        onCreate(x.id)
                      }
                    }}
                    className="flex min-h-[44px] w-full cursor-grab items-center justify-between gap-s2 rounded-sm px-s2 text-left text-14 hover:bg-panel-2 active:cursor-grabbing disabled:cursor-not-allowed disabled:opacity-50 pointer-fine:min-h-8"
                  >
                    <span className="min-w-0 truncate">{typeName(x, lang)}</span>
                    <span className="min-w-0 max-w-[45%] shrink-0 truncate font-mono text-12 text-ink-2">{x.sample_value}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  )
}
