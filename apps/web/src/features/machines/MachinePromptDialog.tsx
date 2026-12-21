import './texts'
import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { getMachine } from './api'
import type { MachineRun } from './api'
import { MachineChips, requirementsOf, useTransformIndex } from './MachineChips'
import { StepNumber } from './StepNumber'
import { defSteps, stepKind, stepText, stepTransforms } from './steps'
import { useMachineRuns } from './useMachineRuns'

/**
 * Pregunta de la machine (F5-11, DESIGN_SYSTEM §17.2). Se abre sola para quien lanzó la ejecución; los demás la
 * abren con «Responder» en la fila del paso. Escape cierra sin responder (la pregunta sigue pendiente) y el foco
 * empieza en «Continuar».
 */
export function MachinePromptDialog() {
  const open = useMachineRuns((s) => s.promptOpen)
  const run = useMachineRuns((s) => s.view?.run)
  const { t } = useTranslation()
  const go = useRef<HTMLButtonElement>(null)
  const show = open && Boolean(run?.prompt)
  return (
    <Dialog open={show} title={t('machines.prompt.title')} onClose={() => useMachineRuns.getState().setPromptOpen(false)} initialFocus={go}>
      {show && run && <Body key={run.prompt!.prompt_id} run={run} go={go} />}
    </Dialog>
  )
}

function Body({ run, go }: { run: MachineRun; go: RefObject<HTMLButtonElement | null> }) {
  const { t, i18n } = useTranslation()
  const prompt = run.prompt!
  const detail = useQuery({ queryKey: ['machine', run.machine_ref], queryFn: () => getMachine(run.machine_ref), staleTime: 60_000 })
  const { byId, nameOf } = useTransformIndex()
  const [busy, setBusy] = useState<'continue' | 'stop' | null>(null)
  const stop = useRef<HTMLButtonElement>(null)
  const last = useRef<'continue' | 'stop' | null>(null)
  const [error, setError] = useState<unknown>(null)
  // implícita: el paso que pide confirmación es el actual; con `prompt_user`, el que viene después
  const nextIndex = prompt.implicit ? run.step_index : run.step_index + 1
  const next = defSteps(detail.data?.definition)[nextIndex]
  const deadline = new Date(prompt.expires_at)
  const time = Number.isNaN(deadline.getTime()) ? null : deadline.toLocaleTimeString(i18n.language, { hour: '2-digit', minute: '2-digit' })

  // al deshabilitar los botones mientras se envía, el foco se pierde: al terminar (con error) vuelve al que se pulsó
  useEffect(() => {
    if (busy) last.current = busy
    else if (last.current) {
      ;(last.current === 'stop' ? stop.current : go.current)?.focus()
      last.current = null
    }
  }, [busy, go])

  const answer = async (a: 'continue' | 'stop') => {
    setBusy(a)
    setError(null)
    try {
      await useMachineRuns.getState().answer(a)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(null)
    }
  }
  const late = error instanceof ApiError && (error.code === 'prompt_mismatch' || error.code === 'prompt_expired' || error.code === 'invalid_state')

  return (
    <div className="flex flex-col gap-s3 text-14">
      {prompt.implicit ? (
        <ul className="flex flex-col gap-s1">
          {(prompt.reasons.length ? prompt.reasons : ['api_key' as const]).map((r) => (
            <li key={r}>{t(`machines.prompt.implicit_${r}`)}</li>
          ))}
        </ul>
      ) : (
        <p className="whitespace-pre-line">{prompt.text}</p>
      )}
      {next && (
        <div>
          <p className="mb-s1 text-13 text-ink-2">{t('machines.prompt.next')}</p>
          <div className="flex items-start gap-s2">
            <StepNumber index={nextIndex} />
            <span className="min-w-0 flex-1">{stepText(t, next, stepKind(next), nameOf).name}</span>
            <MachineChips req={requirementsOf(stepTransforms(next), byId)} />
          </div>
        </div>
      )}
      {time && <p className="text-13 text-ink-2">{t('machines.prompt.deadline', { time })}</p>}
      {error ? <Alert>{late ? t('machines.prompt.late') : errorText(t, error)}</Alert> : null}
      <div className="flex flex-wrap justify-end gap-s2">
        <Button ref={stop} className="text-err" loading={busy === 'stop'} disabled={busy !== null} onClick={() => void answer('stop')}>
          {t('machines.prompt.stop')}
        </Button>
        <Button ref={go} variant="primary" size="lg" loading={busy === 'continue'} disabled={busy !== null} onClick={() => void answer('continue')}>
          {t('machines.prompt.continue')}
        </Button>
      </div>
    </div>
  )
}
