import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { td } from '@/ui/Page'
import { relativeTime } from '@/features/notifications/describe'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Switch } from '../Switch'
import { ClearDatasetDialog } from './ClearDatasetDialog'
import { DatasetSettingsDialog } from './DatasetSettingsDialog'
import { StateChip } from './StateChip'
import { datasetName, DATASETS_KEY, patchDataset, refreshDataset } from './api'
import type { Dataset } from './api'

const COLS = 6

/** Texto del 409/429 de «Actualizar ahora». */
function refreshError(t: ReturnType<typeof useTranslation>['t'], e: unknown): string {
  if (e instanceof ApiError) {
    const data = (e.data ?? {}) as { reason?: string; retry_after?: number }
    if (e.code === 'dataset_running') return t('datasets.errors.running')
    if (e.code === 'dataset_off') return t(`datasets.errors.off_${data.reason === 'package_disabled' || data.reason === 'switched_off' || data.reason === 'datasets_off' ? data.reason : 'switched_off'}`)
    if (e.code === 'refresh_too_soon') return t('datasets.errors.too_soon', { seconds: Math.max(1, Math.ceil(Number(data.retry_after) || 60)) })
    if (e.code === 'contact_email_missing') return t('datasets.errors.contact_email')
  }
  return errorText(t, e)
}

export function DatasetRow({ d, onQueued }: { d: Dataset; onQueued: () => void }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const name = datasetName(d, i18n.language)
  const [settings, setSettings] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [confirmOn, setConfirmOn] = useState(false)
  // «en cola» se muestra hasta que llega una actualización correcta distinta de la que había al pedirla
  const [queued, setQueued] = useState<{ since: string | null } | null>(null)
  const refresh = useMutation({
    mutationFn: () => refreshDataset(d.id),
    onSuccess: () => {
      setQueued({ since: d.last_success_at })
      onQueued()
      void qc.invalidateQueries({ queryKey: DATASETS_KEY })
    },
    onMutate: () => setQueued(null),
  })
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => patchDataset(d.id, { enabled }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: DATASETS_KEY }),
  })
  const abs = (iso: string) => new Date(iso).toLocaleString(i18n.language)
  const when = (iso: string | null) =>
    iso ? (
      <time dateTime={iso} title={abs(iso)}>
        {relativeTime(iso, i18n.language)}
        <span className="sr-only"> ({abs(iso)})</span>
      </time>
    ) : (
      t('common.none')
    )
  const p = d.partitions
  const running = d.state === 'running'
  const showQueued = queued !== null && queued.since === d.last_success_at
  return (
    <>
      <tr>
        <td className={td} data-label={t('datasets.col.name')}>
          <div className="break-words font-medium">{name}</div>
          <div className="break-all font-mono text-12 text-ink-2">{d.id}</div>
          <div className="text-12 text-ink-2">{t('datasets.package', { id: d.package })}</div>
        </td>
        <td className={td} data-label={t('datasets.col.state')}>
          <StateChip state={d.state} />
        </td>
        <td className={`${td} text-13`} data-label={t('datasets.col.updates')}>
          <div>
            <span className="text-ink-2">{t('datasets.last')}: </span>
            {when(d.last_success_at)}
          </div>
          <div>
            <span className="text-ink-2">{t('datasets.next')}: </span>
            {when(d.state === 'off' ? null : d.next_refresh_at)}
          </div>
        </td>
        <td className={td} data-label={t('datasets.col.records')}>
          <div>{d.records.toLocaleString(i18n.language)}</div>
          {p && (
            <div className="text-12 text-ink-2">
              {t('datasets.partitions', { ok: p.ok, empty: p.empty, failed: p.failed, pending: p.pending })}
            </div>
          )}
        </td>
        <td className={`${td} text-13 text-ink-2`} data-label={t('datasets.col.license')}>
          <div className="break-words">{d.source.license ?? t('common.none')}</div>
          {d.source.attribution && <div className="break-words text-12">{d.source.attribution}</div>}
        </td>
        <td className={td} data-label={t('datasets.col.actions')}>
          <div className="flex flex-wrap items-center gap-s2">
            <Button variant="secondary" loading={refresh.isPending} disabled={running} onClick={() => refresh.mutate()} aria-label={`${t('datasets.refresh')}: ${name}`}>
              {t('datasets.refresh')}
            </Button>
            <Button variant="ghost" onClick={() => setSettings(true)} aria-label={`${t('datasets.settings.open')}: ${name}`}>
              {t('datasets.settings.open')}
            </Button>
            <Button variant="ghost" className="text-err" disabled={running} onClick={() => setClearing(true)} aria-label={`${t('datasets.clear.open')}: ${name}`}>
              {t('datasets.clear.open')}
            </Button>
          </div>
          {d.switch && (
            <div className="mt-s1">
              <Switch
                label={`${t('datasets.switch')}: ${name}`}
                hideLabel
                showState
                stateText={{ on: t('datasets.on'), off: t('datasets.off') }}
                checked={d.enabled}
                busy={toggle.isPending}
                onChange={(on) => (on ? setConfirmOn(true) : toggle.mutate(false))}
              />
            </div>
          )}
          <div aria-live="polite">
            {showQueued && !refresh.isError && <p className="mt-s1 text-13 text-ink-2">{t('datasets.queued')}</p>}
            {refresh.isError && <p className="mt-s1 text-13 text-err">{refreshError(t, refresh.error)}</p>}
            {toggle.isError && <p className="mt-s1 text-13 text-err">{errorText(t, toggle.error)}</p>}
          </div>
        </td>
      </tr>
      {d.last_error && (d.state === 'failed' || d.state === 'stale') && (
        <tr>
          <td className={td} colSpan={COLS}>
            <Alert>
              <p className="font-medium">{t('datasets.error_title', { name })}</p>
              <p>{d.last_error}</p>
              <p className="text-13">{t('datasets.error_fix')}</p>
            </Alert>
          </td>
        </tr>
      )}
      {settings && <DatasetSettingsDialog dataset={d} name={name} onClose={() => setSettings(false)} />}
      <ClearDatasetDialog open={clearing} id={d.id} name={name} records={d.records} onClose={() => setClearing(false)} />
      <Dialog open={confirmOn} title={t('datasets.enable.title', { name })} onClose={() => setConfirmOn(false)}>
        <p className="mb-s3 text-14">{t('datasets.enable.warning', { name })}</p>
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={() => setConfirmOn(false)}>
            {t('common.cancel')}
          </Button>
          <Button
            variant="primary"
            onClick={() => {
              setConfirmOn(false)
              toggle.mutate(true)
            }}
          >
            {t('datasets.enable.action')}
          </Button>
        </div>
      </Dialog>
    </>
  )
}
