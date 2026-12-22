import { useEffect, useState } from 'react'
import { AlertTriangle, Ban, Bug, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Clock, Database, Info, Loader2, WifiOff, X, XCircle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import type { RunStatus } from './api'
import { isFinal } from './runView'
import type { LogLine, RunView } from './runView'
import { useRuns } from './runs'

const STATUS: Record<RunStatus, { Icon: LucideIcon; cls: string }> = {
  queued: { Icon: CircleDashed, cls: 'text-ink-2' },
  running: { Icon: Loader2, cls: 'text-info motion-safe:animate-spin' },
  done: { Icon: CheckCircle2, cls: 'text-ok' },
  error: { Icon: XCircle, cls: 'text-err' },
  cancelled: { Icon: Ban, cls: 'text-ink-2' },
}
const LEVEL: Record<LogLine['level'], { Icon: LucideIcon; cls: string }> = {
  debug: { Icon: Bug, cls: 'text-ink-2' },
  info: { Icon: Info, cls: 'text-info' },
  warning: { Icon: AlertTriangle, cls: 'text-warn' },
  error: { Icon: XCircle, cls: 'text-err' },
}

/** Panel «Salida de transforms» (F2-04, F2-05): progreso, log en directo y cancelar. */
export function OutputPanel({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const runs = useRuns((s) => s.runs)
  // se anuncia solo el estado de la última ejecución, no el log ni los recuentos
  const last = runs[0]
  const announce = last ? t('transforms.announce', { name: last.title, status: t(`transforms.status.${last.status}`), count: last.results }) : ''
  return (
    <section aria-labelledby="transforms-output-title" className="flex h-full flex-col">
      <header className="flex min-h-9 shrink-0 items-center gap-s2 border-b border-line bg-panel-2 px-s3">
        <h2 id="transforms-output-title" className="flex-1 text-14 font-semibold">
          {t('transforms.output')}
        </h2>
        <button type="button" aria-label={t('transforms.close_output')} onClick={onClose} className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md hover:bg-panel pointer-fine:h-7 pointer-fine:min-h-0 pointer-fine:min-w-7">
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </header>
      <p aria-live="polite" className="sr-only">
        {announce}
      </p>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {runs.length === 0 ? (
          <p className="p-s3 text-14 text-ink-2">{t('transforms.output_empty')}</p>
        ) : (
          <ul className="divide-y divide-line">
            {runs.map((r) => (
              <RunRow key={r.id} r={r} />
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

function RunRow({ r }: { r: RunView }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(r.logs.length > 0 && r.failed > 0)
  const final = isFinal(r.status)
  // al terminar con errores, el log se despliega solo
  useEffect(() => {
    if (final && r.failed > 0 && r.logs.length > 0) setOpen(true)
  }, [final, r.failed, r.logs.length])
  const [cancelling, setCancelling] = useState(false)
  const { Icon, cls } = STATUS[r.status]
  const input = r.inputCount === 1 ? r.input : r.inputCount > 1 ? t('transforms.input_many', { count: r.inputCount }) : null
  const pct = r.total ? Math.round((100 * r.finished) / r.total) : 0
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <li className="px-s3 py-s2 text-14">
      <div className="flex items-center gap-s2">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="inline-flex min-h-[44px] min-w-0 flex-1 items-center gap-s2 rounded-sm text-left hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent pointer-fine:min-h-7"
        >
          <Chevron size={16} strokeWidth={1.75} aria-hidden className="shrink-0 text-ink-2" />
          <Icon size={16} strokeWidth={1.75} aria-hidden className={`shrink-0 ${cls}`} />
          <span className="min-w-0 flex-1 truncate" title={input ? `${r.title} · ${input}` : r.title}>
            <span className="font-medium">{r.title}</span>
            {input && (
              <>
                <span aria-hidden className="text-ink-2">
                  {' · '}
                </span>
                <span className="sr-only">, </span>
                <span className={r.inputCount === 1 ? 'font-mono text-13 text-ink-2' : 'text-13 text-ink-2'}>{input}</span>
              </>
            )}
          </span>
          <span className="shrink-0 text-13 text-ink-2">{t(`transforms.status.${r.status}`)}</span>
        </button>
        {!isFinal(r.status) && (
          <Button
            variant="ghost"
            loading={cancelling}
            aria-label={`${t('transforms.cancel')}: ${r.title}`}
            onClick={async () => {
              setCancelling(true)
              try {
                await useRuns.getState().cancel(r.id)
              } finally {
                setCancelling(false)
              }
            }}
          >
            {t('transforms.cancel')}
          </Button>
        )}
        {isFinal(r.status) && (
          <button type="button" aria-label={t('transforms.dismiss', { name: r.title })} onClick={() => useRuns.getState().dismiss(r.id)} className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-ink-2 hover:bg-panel-2 pointer-fine:h-7 pointer-fine:min-h-0 pointer-fine:min-w-7">
            <X size={14} strokeWidth={1.75} aria-hidden />
          </button>
        )}
      </div>
      <div className="mt-s1 flex min-w-0 flex-wrap items-center gap-x-s3 gap-y-s1 pl-s6 text-13 text-ink-2">
        <div
          role="progressbar"
          aria-label={t('transforms.progress_of', { name: r.title })}
          aria-valuemin={0}
          aria-valuemax={r.total}
          aria-valuenow={r.finished}
          className="h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-line"
        >
          <div className={`h-full ${r.failed ? 'bg-err' : 'bg-accent'}`} style={{ width: `${pct}%` }} />
        </div>
        <span>{t('transforms.progress', { done: r.finished, total: r.total })}</span>
        <span>{t('transforms.results', { count: r.results })}</span>
        {r.cached > 0 && (
          <span className="inline-flex items-center gap-s1 text-warn">
            <Database size={12} strokeWidth={1.75} aria-hidden />
            {t('transforms.cached', { count: r.cached })}
          </span>
        )}
        {r.failed > 0 && <span className="text-err">{t('transforms.failed', { count: r.failed })}</span>}
        {r.stale && (
          <span className="inline-flex items-center gap-s1">
            <WifiOff size={12} strokeWidth={1.75} aria-hidden />
            {t('transforms.stale')}
          </span>
        )}
      </div>
      {open && (
        <ol className="mt-s2 grid max-h-48 gap-px overflow-y-auto rounded-sm bg-canvas p-s2 font-mono text-12">
          {r.logs.length === 0 && <li className="text-ink-2">{t('transforms.no_log')}</li>}
          {r.logs.map((l) => {
            const lv = LEVEL[l.level]
            if (l.quota) {
              return (
                <li key={l.n} className="flex items-start gap-s2 text-warn" data-retry-after={l.quota.retryAfter ?? undefined}>
                  <Clock size={12} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                  <span className="sr-only">{t('transforms.level.warning')}: </span>
                  <span className="min-w-0 whitespace-pre-wrap break-words">{l.message}</span>
                </li>
              )
            }
            return (
              <li key={l.n} className="flex items-start gap-s2">
                <lv.Icon size={12} strokeWidth={1.75} aria-hidden className={`mt-0.5 shrink-0 ${lv.cls}`} />
                <span className="sr-only">{t(`transforms.level.${l.level}`)}: </span>
                <span className="min-w-0 whitespace-pre-wrap break-words">{l.message}</span>
              </li>
            )
          })}
        </ol>
      )}
    </li>
  )
}
