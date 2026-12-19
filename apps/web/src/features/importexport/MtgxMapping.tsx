import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import type { EntityType } from '@/lib/catalog.generated'
import { buildMtgxMapping, initialTypeMap } from './mapping'
import type { ImportPreview, MtgxMapping as Mapping } from './types'
import { TypePicker } from './TypePicker'

/** Equivalencia «tipo del fichero → tipo de Rastro» de un `.mtgx`, con la propuesta de la API editable. */
export function MtgxMapping({
  preview,
  types,
  busy,
  onStart,
}: {
  preview: ImportPreview
  types: EntityType[]
  busy: boolean
  onStart: (m: Mapping) => void
}) {
  const { t } = useTranslation()
  const [map, setMap] = useState(() => initialTypeMap(preview.types_found, preview.suggested.types))
  return (
    <div className="flex flex-col gap-s4">
      <p className="text-14 text-ink-2">{t('importexport.mtgx.intro')}</p>
      <ul aria-label={t('importexport.mtgx.title')} className="flex flex-col gap-s2">
        {Object.entries(preview.types_found).map(([fileType, count]) => (
          <li key={fileType} className="flex flex-col gap-s1 rounded-md border border-line p-s2 sm:flex-row sm:items-center sm:justify-between">
            <span className="min-w-0 break-words font-mono text-13">{t('importexport.mtgx.row', { type: fileType, count })}</span>
            <div className="sm:w-3/5">
              <TypePicker
                types={types}
                value={map[fileType] ?? ''}
                onChange={(id) => setMap({ ...map, [fileType]: id })}
                searchLabel={t('importexport.mtgx.search', { type: fileType })}
                selectLabel={t('importexport.mtgx.select', { type: fileType })}
              />
            </div>
          </li>
        ))}
      </ul>
      <div>
        <Button variant="primary" size="lg" loading={busy} onClick={() => onStart(buildMtgxMapping(map))}>
          {t('importexport.map.start')}
        </Button>
      </div>
    </div>
  )
}
