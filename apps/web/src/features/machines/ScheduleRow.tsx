import './automationTexts'
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pause, Play, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { getMachineRun } from './api'
import { cronProblem, parseCron } from './cron'
import { describeCron } from './cronText'
import { deleteSchedule, patchSchedule, schedulesKey } from './automationApi'
import type { Schedule } from './automationApi'
import { WarnNote } from './WarnNote'

/** Una programación de la lista: su ritmo en llano, la próxima y la última ejecución, y pausar, reanudar o borrar. */
export function ScheduleRow({ s, canEdit }: { s: Schedule; canEdit: boolean }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const refresh = () => void qc.invalidateQueries({ queryKey: schedulesKey(s.graph_id) })
  const toggleBtn = useRef<HTMLButtonElement>(null)
  // el botón se bloquea mientras se envía (un doble clic no lanza dos veces): al acabar, el foco vuelve a él
  const toggle = useMutation({
    mutationFn: () => patchSchedule(s.id, { enabled: !s.enabled }),
    onSuccess: refresh,
    onSettled: () => requestAnimationFrame(() => toggleBtn.current?.focus()),
  })
  const remove = useMutation({ mutationFn: () => deleteSchedule(s.id), onSuccess: refresh })
  // el diff de la última ejecución vive en la ejecución, no en la programación
  const last = useQuery({ queryKey: ['machine-run', s.last_run_id], queryFn: () => getMachineRun(s.last_run_id!), enabled: Boolean(s.last_run_id), staleTime: 30_000 })
  const diff = last.data?.diff as { new?: number; gone?: number } | null | undefined
  const when = (iso: string) => new Intl.DateTimeFormat(i18n.language, { timeZone: s.tz, dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso))
  const human = cronProblem(s.cron) === null ? describeCron(t, parseCron(s.cron), i18n.language) : s.cron
  const err = (toggle.error ?? remove.error) as { code?: string } | null
  return (
    <li className="rounded-md border border-line p-s3 text-14">
      <p className="break-words font-medium">{s.display_name}</p>
      <p className="mt-s1">{human}</p>
      <p className="font-mono text-12 text-ink-2">
        {s.cron} · {s.tz}
      </p>
      <dl className="mt-s2 grid grid-cols-[auto_1fr] gap-x-s2 gap-y-s1 text-13">
        <dt className="text-ink-2">{t('automation.schedules.next')}</dt>
        <dd>{s.enabled && s.next_run_at ? <time dateTime={s.next_run_at}>{when(s.next_run_at)}</time> : t('automation.schedules.paused')}</dd>
        <dt className="text-ink-2">{t('automation.schedules.last')}</dt>
        <dd>
          {!s.last_run_id
            ? t('automation.schedules.never')
            : diff && typeof diff.new === 'number' && typeof diff.gone === 'number'
              ? t('automation.schedules.diff', { new: t('automation.schedules.diff_new', { count: diff.new }), gone: t('automation.schedules.diff_gone', { count: diff.gone }) })
              : last.data
                ? t(`automation.schedules.run.${last.data.status}`, { defaultValue: t('automation.schedules.run.other') })
                : '…'}
        </dd>
      </dl>
      {!s.enabled && s.stopped_reason && (
        <div className="mt-s2">
          <WarnNote>{t(`automation.schedules.stopped.${s.stopped_reason}`, { defaultValue: t('automation.schedules.stopped.other') })}</WarnNote>
        </div>
      )}
      {s.retry_until && s.enabled && <p className="mt-s2 text-13 text-ink-2">{t('automation.schedules.retrying', { time: when(s.retry_until) })}</p>}
      {err && <Alert className="mt-s2">{t(`automation.errors.${err.code}`, { defaultValue: t('automation.errors.unknown') })}</Alert>}
      {canEdit && !asking && (
        <div className="mt-s2 flex flex-wrap gap-s1">
          <Button ref={toggleBtn} variant="ghost" loading={toggle.isPending} aria-label={t(s.enabled ? 'automation.schedules.pause_named' : 'automation.schedules.resume_named', { name: s.display_name })} onClick={() => toggle.mutate()}>
            {s.enabled ? <Pause size={16} strokeWidth={1.75} aria-hidden /> : <Play size={16} strokeWidth={1.75} aria-hidden />}
            {t(s.enabled ? 'automation.schedules.pause' : 'automation.schedules.resume')}
          </Button>
          <Button variant="ghost" className="text-err" aria-label={t('automation.schedules.delete_named', { name: s.display_name })} onClick={() => setAsking(true)}>
            <Trash2 size={16} strokeWidth={1.75} aria-hidden />
            {t('automation.schedules.delete')}
          </Button>
        </div>
      )}
      {asking && (
        <div role="group" aria-label={t('automation.schedules.delete_title')} className="mt-s2 rounded-md border border-err p-s3 text-13">
          <p>{t('automation.schedules.delete_text', { name: s.display_name })}</p>
          <div className="mt-s2 flex flex-wrap justify-end gap-s2">
            <Button onClick={() => setAsking(false)}>{t('common.cancel')}</Button>
            <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>
              {t('automation.schedules.delete')}
            </Button>
          </div>
        </div>
      )}
    </li>
  )
}
