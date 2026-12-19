import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import type { ImportJob } from './types'

/** Barra de avance de la importación (se actualiza con cada sondeo) y su botón de cancelar. */
export function ProgressView({ job, onCancel }: { job: ImportJob; onCancel: () => void }) {
  const { t } = useTranslation()
  const pct = Math.max(0, Math.min(100, Math.round(job.progress)))
  return (
    <div className="flex flex-col gap-s3">
      <p className="break-words text-14">{t('importexport.progress.title', { name: job.filename })}</p>
      <div
        role="progressbar"
        aria-label={t('importexport.progress.label')}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="h-2 w-full overflow-hidden rounded-full bg-panel-2"
      >
        <div className="h-full bg-accent motion-safe:transition-[width] motion-safe:duration-200" style={{ width: `${pct}%` }} />
      </div>
      <p role="status" className="text-13 tabular-nums text-ink-2">
        {job.status === 'queued' ? t('importexport.progress.queued') : t('importexport.progress.pct', { pct })}
      </p>
      <div>
        <Button onClick={onCancel}>{t('importexport.import.cancel')}</Button>
      </div>
    </div>
  )
}
