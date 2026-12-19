import { Boxes } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { collectionLabel, openCollection, useCollections } from './store'

/** Las colecciones del lienzo como botones: la ruta de teclado para abrirlas (el lienzo WebGL no la tiene). */
export function CollectionList() {
  const { t } = useTranslation()
  const cols = useCollections((s) => s.cols)
  if (!cols.length) return null
  return (
    <section aria-labelledby="col-list" className="mt-s4 grid gap-s2 border-t border-line pt-s3">
      <h3 id="col-list" className="text-13 font-semibold text-ink-2">
        {t('collections.list_title', { count: cols.length })}
      </h3>
      <ul className="grid">
        {cols.map((c) => (
          <li key={c.key}>
            <button
              type="button"
              onClick={() => openCollection(c.key)}
              className="flex min-h-[44px] w-full items-center gap-s2 rounded-sm px-s1 text-left hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-accent pointer-fine:min-h-8"
            >
              <Boxes size={16} strokeWidth={1.75} aria-hidden className="shrink-0 text-ink-2" />
              {collectionLabel(c)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
