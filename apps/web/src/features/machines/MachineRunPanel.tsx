import './texts'
import { useEffect, useId, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Maximize2, OctagonX, Pause, Play, WifiOff, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '@/features/graph/store'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { getMachine, isFinalRun } from './api'
import type { RunStep } from './api'
import { useTransformIndex } from './MachineChips'
import { elapsed, RUN_ICON } from './runIcons'
import { clearStepHighlight, RunStepRow } from './RunStepRow'
import { defSteps } from './steps'
import { useMachineRuns } from './useMachineRuns'

const ERRORS = new Set(['max_entities', 'max_jobs', 'deadline', 'prompt_timeout', 'expr_cost', 'forbidden', 'legal_basis_required', 'transform_unavailable', 'internal', 'quota_exceeded', 'api_key_missing', 'props_too_large'])

/** Tiempo transcurrido, al segundo mientras la ejecución sigue. */
function useElapsed(from: string, to: string | null): string {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (to) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [to])
  const start = Date.parse(from)
  return Number.isFinite(start) ? elapsed((to ? Date.parse(to) : now) - start) : ''
}

/** Panel de ejecución de machine (F5-10, F5-11, DESIGN_SYSTEM §17.2), en la pestaña «Machine» del panel inferior. */
export function MachineRunPanel({ onClose }: { onClose: () => void }) {
  const view = useMachineRuns((s) => s.view)
  if (!view) return null
  return <Body onClose={onClose} />
}

function Body({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const view = useMachineRuns((s) => s.view)!
  const undo = useMachineRuns((s) => s.undo)
  const answeredElsewhere = useMachineRuns((s) => s.answeredElsewhere)
  const fitOffered = useMachineRuns((s) => s.fitOffered)
  const readOnly = useGraphStore((s) => s.readOnly)
  const { run, produced, stale } = view
  const titleId = useId()
  const detail = useQuery({ queryKey: ['machine', run.machine_ref], queryFn: () => getMachine(run.machine_ref), staleTime: 60_000 })
  const { nameOf } = useTransformIndex()
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const cancelBtn = useRef<HTMLButtonElement>(null)
  const confirmBox = useRef<HTMLDivElement>(null)
  const wasConfirming = useRef(false)
  const time = useElapsed(run.created_at, run.finished_at)
  const final = isFinalRun(run.status)
  const canAct = !readOnly && !final
  useEffect(() => () => clearStepHighlight(), [])
  // el bloque de confirmación recibe el foco al abrirse; al cerrarse sin cancelar, vuelve a «Cancelar machine»
  useEffect(() => {
    if (confirming) confirmBox.current?.focus()
    else if (wasConfirming.current) cancelBtn.current?.focus()
    wasConfirming.current = confirming
  }, [confirming])

  const defs = defSteps(detail.data?.definition)
  const runSteps = run.steps ?? []
  const total = Math.max(defs.length, run.steps_total, ...runSteps.map((s) => s.index + 1))
  const byIndex = new Map<number, RunStep>()
  for (const s of runSteps) if (!byIndex.has(s.index) || byIndex.get(s.index)!.seq < s.seq) byIndex.set(s.index, s)
  const current = Math.min(total, run.step_index + 1)

  const act = async (action: 'pause' | 'resume' | 'cancel') => {
    setBusy(action)
    setError(null)
    try {
      await useMachineRuns.getState().control(action)
      setConfirming(false)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(null)
    }
  }

  const { Icon, cls } = RUN_ICON[run.status]
  const status = t(`machines.status.${run.status}`)
  const errText = run.error ? (ERRORS.has(run.error.code) ? t(`machines.error.${run.error.code}`) : run.error.message || t('machines.error.unknown')) : null
  const pausable = canAct && !run.pause_requested && ['queued', 'running', 'waiting_capacity'].includes(run.status)

  return (
    <section aria-labelledby={titleId} className="flex h-full min-h-0 flex-col">
      <header className="flex min-h-9 shrink-0 flex-wrap items-center gap-x-s3 gap-y-s1 border-b border-line bg-panel-2 px-s3 py-s1">
        <h2 id={titleId} className="min-w-0 flex-1 truncate text-14 font-semibold">
          {run.display_name}
        </h2>
        <span className="inline-flex items-center gap-s1 text-13">
          <Icon size={16} strokeWidth={1.75} aria-hidden className={cls} />
          {status}
        </span>
        <span className="text-13 text-ink-2">{t('machines.panel.step_of', { n: current, total })}</span>
        {time && <span className="text-13 tabular-nums text-ink-2">{t('machines.panel.elapsed', { time })}</span>}
        <span className="flex flex-wrap items-center gap-s1">
          {pausable && (
            <Button variant="ghost" loading={busy === 'pause'} onClick={() => void act('pause')}>
              <Pause size={16} strokeWidth={1.75} aria-hidden />
              {t('machines.panel.pause')}
            </Button>
          )}
          {canAct && run.status === 'paused' && (
            <Button variant="ghost" loading={busy === 'resume'} onClick={() => void act('resume')}>
              <Play size={16} strokeWidth={1.75} aria-hidden />
              {t('machines.panel.resume')}
            </Button>
          )}
          {canAct && !confirming && (
            <Button ref={cancelBtn} variant="secondary" className="text-err" onClick={() => setConfirming(true)}>
              <OctagonX size={16} strokeWidth={1.75} aria-hidden />
              {t('machines.panel.cancel')}
            </Button>
          )}
        </span>
        <button
          type="button"
          aria-label={t('machines.panel.close')}
          onClick={onClose}
          className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md hover:bg-panel pointer-fine:h-7 pointer-fine:min-h-0 pointer-fine:min-w-7"
        >
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </header>
      <p aria-live="polite" className="sr-only">
        {t('machines.panel.announce', { name: run.display_name, status })}
      </p>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {confirming && canAct && (
          <div ref={confirmBox} tabIndex={-1} role="alert" className="m-s2 flex flex-wrap items-center gap-s2 rounded-md border border-err px-s3 py-s2 text-14 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
            <span className="flex-1">{t('machines.panel.cancel_confirm')}</span>
            <Button variant="danger" loading={busy === 'cancel'} onClick={() => void act('cancel')}>
              {t('machines.panel.cancel_yes')}
            </Button>
            <Button onClick={() => setConfirming(false)}>{t('machines.panel.cancel_no')}</Button>
          </div>
        )}
        {run.pause_requested && !final && run.status !== 'paused' && <p className="px-s3 pt-s2 text-13 text-ink-2">{t('machines.panel.pausing')}</p>}
        {run.status === 'waiting_capacity' && <p className="px-s3 pt-s2 text-13 text-ink-2">{t('machines.capacity_hint')}</p>}
        {errText && <Alert className="m-s2 text-13">{errText}</Alert>}
        {error ? <Alert className="m-s2 text-13">{errorText(t, error)}</Alert> : null}
        {fitOffered && (
          <p className="flex flex-wrap items-center gap-s2 px-s3 pt-s2 text-13 text-ink-2">
            {t('machines.panel.fit_hint')}
            <Button onClick={() => useMachineRuns.getState().fitView()}>
              <Maximize2 size={16} strokeWidth={1.75} aria-hidden />
              {t('machines.panel.fit')}
            </Button>
          </p>
        )}
        {answeredElsewhere && <Alert kind="info" className="m-s2 text-13">{t('machines.panel.answered')}</Alert>}
        {stale && (
          <p className="flex items-center gap-s1 px-s3 pt-s2 text-13 text-warn">
            <WifiOff size={14} strokeWidth={1.75} aria-hidden />
            {t('machines.panel.stale')}
          </p>
        )}
        <ol aria-label={t('machines.panel.steps')} className="divide-y divide-line">
          {Array.from({ length: total }, (_, i) => {
            const st = byIndex.get(i)
            return (
              <RunStepRow
                key={i}
                run={run}
                index={i}
                step={st}
                def={defs[i]}
                produced={produced[i]}
                nameOf={nameOf}
                undo={st ? undo[st.seq] : undefined}
                canAct={!readOnly}
                onAnswer={() => useMachineRuns.getState().setPromptOpen(true)}
                onUndo={(seq) => void useMachineRuns.getState().undoDelete(seq)}
              />
            )
          })}
        </ol>
      </div>
    </section>
  )
}
