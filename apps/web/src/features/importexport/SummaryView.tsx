import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { typeName, useCatalog } from '../graph/catalog'
import type { ImportJob, ImportSummary, SkippedRow } from './types'

const SHOWN = 20

const COUNTS: { key: keyof ImportSummary; only?: boolean }[] = [
  { key: 'entities_created' },
  { key: 'entities_merged' },
  { key: 'links_created' },
  { key: 'links_merged' },
  { key: 'skipped_count' },
  { key: 'evidences_kept', only: true },
  { key: 'evidences_dropped', only: true },
]

/** Resultado de una importación: contadores, filas saltadas con su motivo, avisos o el error. */
export function SummaryView({ job, undoable }: { job: ImportJob; undoable: boolean }) {
  const { t, i18n } = useTranslation()
  const catalog = useCatalog().data
  /** El motivo en el idioma de la interfaz si el servidor dio su código; si no, el texto del servidor. */
  const why = (r: SkippedRow): string => {
    if (r.code !== 'invalid_value') return r.reason
    // sin catálogo (o un tipo que no conoce) se nombra por su id, pero en el idioma de la interfaz
    const type = catalog?.types.find((x) => x.id === r.type_id)
    return t('importexport.summary.invalid_value', { value: r.value ?? '', type: type ? typeName(type, i18n.language) : (r.type_id ?? '') })
  }
  if (job.status === 'cancelled') return <Alert kind="info">{t('importexport.summary.cancelled')}</Alert>
  if (job.status === 'error')
    return (
      <Alert>
        <p className="font-medium">{t('importexport.summary.failed')}</p>
        <p>{job.error || t('importexport.summary.unknown_error')}</p>
      </Alert>
    )
  const s = job.summary
  const skipped = s.skipped ?? []
  const total = s.skipped_count ?? skipped.length
  return (
    <div className="flex flex-col gap-s3">
      <Alert kind="ok">
        <p className="font-medium">{t('importexport.summary.done')}</p>
        {undoable && <p className="text-ink-2">{t('importexport.summary.undo_hint')}</p>}
      </Alert>
      <dl className="grid grid-cols-[1fr_auto] gap-x-s4 gap-y-s1 text-14">
        {COUNTS.map(({ key, only }) => {
          const n = (s[key] as number | undefined) ?? 0
          if (only && !n) return null
          return (
            <div key={key} className="contents">
              <dt>{t(`importexport.summary.${key === 'skipped_count' ? 'skipped' : key}`)}</dt>
              <dd className="text-right font-mono tabular-nums">{n}</dd>
            </div>
          )
        })}
      </dl>
      {skipped.length > 0 && (
        <section aria-labelledby="sum-skipped">
          <h3 id="sum-skipped" className="mb-s1 text-14 font-semibold">
            {t('importexport.summary.skipped_list')}
          </h3>
          <ul className="max-h-40 list-disc overflow-y-auto pl-s4 text-13">
            {skipped.slice(0, SHOWN).map((r, i) => (
              <li key={i} className="break-words">
                {r.row == null
                  ? t('importexport.summary.skipped_norow', { reason: why(r) })
                  : t('importexport.summary.skipped_row', { row: r.row, reason: why(r) })}
              </li>
            ))}
          </ul>
          {total > Math.min(skipped.length, SHOWN) && <p className="mt-s1 text-13 text-ink-2">{t('importexport.summary.more', { count: total - Math.min(skipped.length, SHOWN) })}</p>}
        </section>
      )}
      {(s.warnings?.length ?? 0) > 0 && (
        <section aria-labelledby="sum-warn">
          <h3 id="sum-warn" className="mb-s1 text-14 font-semibold">
            {t('importexport.summary.warnings')}
          </h3>
          <ul className="max-h-32 list-disc overflow-y-auto pl-s4 text-13">
            {s.warnings!.map((w, i) => (
              <li key={i} className="break-words">
                {w}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
