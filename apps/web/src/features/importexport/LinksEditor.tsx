import { Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import type { LinkDraft } from './mapping'
import { ctl } from './styles'

/** Enlaces entre dos columnas-entidad con una etiqueta (la fila crea el enlace si crea las dos entidades). */
export function LinksEditor({
  links,
  entities,
  onChange,
}: {
  links: LinkDraft[]
  entities: { index: number; name: string }[]
  onChange: (links: LinkDraft[]) => void
}) {
  const { t } = useTranslation()
  const patch = (i: number, p: Partial<LinkDraft>) => onChange(links.map((l, j) => (i === j ? { ...l, ...p } : l)))
  const col = (i: number, key: 'source' | 'target', label: string) => (
    <select
      aria-label={`${label} (${t('importexport.map.link_n', { n: i + 1 })})`}
      value={links[i]![key] ?? ''}
      onChange={(e) => patch(i, { [key]: e.target.value === '' ? null : Number(e.target.value) })}
      className={ctl}
    >
      <option value="">{t('importexport.map.pick')}</option>
      {entities.map((c) => (
        <option key={c.index} value={c.index}>
          {c.name}
        </option>
      ))}
    </select>
  )
  return (
    <section aria-labelledby="map-links" className="flex flex-col gap-s2">
      <h3 id="map-links" className="text-14 font-semibold">
        {t('importexport.map.links')}
      </h3>
      {links.length === 0 && <p className="text-13 text-ink-2">{t('importexport.map.links_none')}</p>}
      {entities.length < 2 && <p className="text-13 text-ink-2">{t('importexport.map.links_need')}</p>}
      <ul className="flex flex-col gap-s2">
        {links.map((l, i) => (
          <li key={i} className="flex flex-col gap-s1 rounded-md border border-line p-s2 sm:flex-row sm:items-center">
            {col(i, 'source', t('importexport.map.link_source'))}
            <input
              aria-label={`${t('importexport.map.link_label')} (${t('importexport.map.link_n', { n: i + 1 })})`}
              placeholder={t('importexport.map.link_label')}
              value={l.label}
              maxLength={100}
              onChange={(e) => patch(i, { label: e.target.value })}
              className={ctl}
            />
            {col(i, 'target', t('importexport.map.link_target'))}
            <Button variant="ghost" aria-label={t('importexport.map.link_remove', { n: i + 1 })} onClick={() => onChange(links.filter((_, j) => j !== i))}>
              <Trash2 size={16} strokeWidth={1.75} aria-hidden />
            </Button>
          </li>
        ))}
      </ul>
      <div>
        <Button disabled={entities.length < 2} onClick={() => onChange([...links, { source: null, target: null, label: '' }])}>
          <Plus size={16} strokeWidth={1.75} aria-hidden />
          {t('importexport.map.link_add')}
        </Button>
      </div>
    </section>
  )
}
