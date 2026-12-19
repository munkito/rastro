import { useTranslation } from 'react-i18next'
import type { EntityType } from '@/lib/catalog.generated'
import type { ColumnDraft, ColumnRole } from './mapping'
import { ctl } from './styles'
import { TypePicker } from './TypePicker'

/** Una columna del fichero y qué hacer con ella: ignorarla, entidad de un tipo o propiedad de otra columna. */
export function ColumnRow({
  index,
  name,
  sample,
  draft,
  owners,
  types,
  onChange,
}: {
  index: number
  name: string
  sample: string
  draft: ColumnDraft
  /** Columnas que son entidad (menos esta), por si es una propiedad. */
  owners: { index: number; name: string }[]
  types: EntityType[]
  onChange: (next: ColumnDraft) => void
}) {
  const { t } = useTranslation()
  const setRole = (role: ColumnRole) => {
    if (role === 'property') onChange({ ...draft, role, of: draft.of ?? owners[0]?.index ?? null, name: draft.name || name })
    else onChange({ ...draft, role })
  }
  return (
    <li className="flex flex-col gap-s2 rounded-md border border-line p-s2">
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-s2">
        <span className="min-w-0 break-words text-14 font-medium">{name}</span>
        {sample && <span className="min-w-0 truncate font-mono text-12 text-ink-2">{t('importexport.map.sample', { value: sample })}</span>}
      </div>
      <select aria-label={t('importexport.map.role', { name })} value={draft.role} onChange={(e) => setRole(e.target.value as ColumnRole)} className={ctl}>
        <option value="ignore">{t('importexport.map.role_ignore')}</option>
        <option value="entity">{t('importexport.map.role_entity')}</option>
        <option value="property">{t('importexport.map.role_property')}</option>
      </select>
      {draft.role === 'entity' && (
        <TypePicker
          types={types}
          value={draft.typeId}
          onChange={(typeId) => onChange({ ...draft, typeId })}
          searchLabel={t('importexport.map.type_search', { name })}
          selectLabel={t('importexport.map.type_select', { name })}
        />
      )}
      {draft.role === 'property' && (
        <div className="flex min-w-0 flex-col gap-s1 sm:flex-row">
          <select
            aria-label={`${t('importexport.map.prop_of')} (${name})`}
            value={draft.of ?? ''}
            onChange={(e) => onChange({ ...draft, of: e.target.value === '' ? null : Number(e.target.value) })}
            className={ctl}
          >
            <option value="">{t('importexport.map.prop_choose')}</option>
            {owners
              .filter((o) => o.index !== index)
              .map((o) => (
                <option key={o.index} value={o.index}>
                  {o.name}
                </option>
              ))}
          </select>
          <input
            aria-label={`${t('importexport.map.prop_name')} (${name})`}
            placeholder={t('importexport.map.prop_name')}
            value={draft.name}
            onChange={(e) => onChange({ ...draft, name: e.target.value })}
            maxLength={100}
            className={ctl}
          />
        </div>
      )}
    </li>
  )
}
