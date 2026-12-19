import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { EntityType } from '@/lib/catalog.generated'
import { typeName } from '../graph/catalog'
import { ctl } from './styles'

/**
 * Selector de tipo de entidad con filtro: un campo de búsqueda y la lista de los tipos que coinciden
 * (por nombre en cualquier idioma o por id). El tipo elegido siempre sigue en la lista.
 */
export function TypePicker({
  types,
  value,
  onChange,
  searchLabel,
  selectLabel,
}: {
  types: EntityType[]
  value: string
  onChange: (id: string) => void
  searchLabel: string
  selectLabel: string
}) {
  const { t, i18n } = useTranslation()
  const [q, setQ] = useState('')
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase()
    if (!n) return types
    return types.filter((x) => x.id === value || [x.id, x.display_name, x.display_name_en].some((s) => s.toLowerCase().includes(n)))
  }, [types, q, value])
  return (
    <div className="flex min-w-0 flex-col gap-s1 sm:flex-row">
      <input
        type="search"
        aria-label={searchLabel}
        placeholder={t('importexport.map.type_filter')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className={`${ctl} sm:max-w-40`}
      />
      <select aria-label={selectLabel} value={value} onChange={(e) => onChange(e.target.value)} className={ctl}>
        <option value="">{shown.length ? t('importexport.map.type_choose') : t('importexport.map.type_none')}</option>
        {shown.map((x) => (
          <option key={x.id} value={x.id}>
            {typeName(x, i18n.language)}
          </option>
        ))}
      </select>
    </div>
  )
}
