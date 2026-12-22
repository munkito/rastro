import './texts'
import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import type { MachineRun } from './api'
import { MachineChips, requirementsOf, useTransformIndex } from './MachineChips'
import { StepNumber } from './StepNumber'
import { stepKind, stepText, stepTransforms } from './steps'
import { remaining } from './timing'
import { useTypeName } from './typeNames'
import { useNow } from './useNow'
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
  const { byId, nameOf } = useTransformIndex()
  const typeOf = useTypeName()
  const now = useNow()
  const [busy, setBusy] = useState<'continue' | 'stop' | null>(null)
  const stop = useRef<HTMLButtonElement>(null)
  const last = useRef<'continue' | 'stop' | null>(null)
  const [error, setError] = useState<unknown>(null)
  // El paso sale de la definición congelada de la ejecución (la que se va a ejecutar), nunca de la machine
  // editable: su autor podría haberla cambiado desde el lanzamiento (hallazgo F15).
  const nextIndex = prompt.next_step?.index ?? 0
  const next = prompt.next_step?.step
  const deadline = new Date(prompt.expires_at)
  const valid = !Number.isNaN(deadline.getTime())
  const time = valid ? deadline.toLocaleTimeString(i18n.language, { hour: '2-digit', minute: '2-digit' }) : null
  // hora del plazo y, entre paréntesis, lo que falta, para no confundirla con el tiempo transcurrido
  const left = remaining(deadline.getTime() - now)
  const leftText = t(`machines.prompt.left_${left.key}`, { n: left.n, h: left.h, m: left.m })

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
            <span className="min-w-0 flex-1">{stepText(t, next, stepKind(next), nameOf, typeOf).name}</span>
            <MachineChips req={requirementsOf(stepTransforms(next), byId)} />
          </div>
        </div>
      )}
      {time && <p className="text-13 text-ink-2">{t('machines.prompt.deadline', { time, left: leftText })}</p>}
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
