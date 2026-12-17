import { useMemo, useState } from 'react'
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
}: {
  types: EntityType[]
  disabled: boolean
  onCreate: (typeId: string) => void
}) {
  const { t, i18n } = useTranslation()
  const [q, setQ] = useState('')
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

  return (
    <section aria-label={t('graph.palette.title')} className="flex h-full min-h-0 flex-col">
      <div className="border-b border-line bg-panel-2 px-s3 py-s2">
        <h2 className="mb-s2 text-14 font-semibold">{t('graph.palette.title')}</h2>
        <label className="sr-only" htmlFor="palette-search">
          {t('graph.palette.search')}
        </label>
        <input
          id="palette-search"
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t('graph.palette.search')}
          className="h-8 w-full rounded-sm border border-line-strong bg-panel px-s2 text-14 text-ink placeholder:text-ink-2"
        />
        <p className="mt-s1 text-12 text-ink-2">{t('graph.palette.hint')}</p>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-s2">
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
                    draggable={!disabled}
                    disabled={disabled}
                    title={t('graph.palette.item', { name: typeName(x, lang), sample: x.sample_value })}
                    onDragStart={(e) => {
                      e.dataTransfer.setData(DRAG_MIME, x.id)
                      e.dataTransfer.effectAllowed = 'copy'
                    }}
                    onDoubleClick={() => onCreate(x.id)}
                    onKeyDown={(e) => {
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
    </section>
  )
}
