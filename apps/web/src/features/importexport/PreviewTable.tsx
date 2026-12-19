import { useTranslation } from 'react-i18next'
import { TableWrap } from '@/ui/Page'

/** Las filas de muestra del fichero (solo lectura; el desplazamiento es de la caja, no de la página). */
export function PreviewTable({ names, rows }: { names: string[]; rows: string[][] }) {
  const { t } = useTranslation()
  return (
    <section aria-labelledby="map-preview" className="flex flex-col gap-s1">
      <h3 id="map-preview" className="text-14 font-semibold">
        {t('importexport.map.preview')} <span className="font-normal text-ink-2">· {t('importexport.map.rows', { count: rows.length })}</span>
      </h3>
      <TableWrap label={t('importexport.map.preview_label')}>
        <thead>
          <tr className="bg-panel-2">
            {names.map((n, i) => (
              <th key={i} scope="col" className="whitespace-nowrap px-s2 py-s1 text-13 font-semibold">
                {n}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-line">
              {names.map((_, j) => (
                <td key={j} className="max-w-56 truncate px-s2 py-s1 font-mono text-12" title={r[j] ?? ''}>
                  {r[j] ?? ''}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </TableWrap>
    </section>
  )
}
