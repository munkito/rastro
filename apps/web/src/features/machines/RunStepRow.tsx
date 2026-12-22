import './texts'
import { Undo2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useViewStore } from '@/features/analysis/viewStore'
import type { Marked } from '@/features/analysis/viewStore'
import type { MachineStep } from '@/lib/catalog.generated'
import { Button } from '@/ui/Button'
import type { MachineRun, RunStep } from './api'
import { STEP_ICON, stepView } from './runIcons'
import { StepNumber } from './StepNumber'
import { stepKind, stepText } from './steps'
import { useTypeName } from './typeNames'
import type { UndoEntry } from './useMachineRuns'

/** Lo marcado antes de resaltar un paso, para devolverlo al salir (no se pisa un camino o una búsqueda). */
let saved: { prev: Marked | null; mine: Marked } | null = null

export function highlightStep(ids: string[] | undefined): void {
  const vs = useViewStore.getState()
  if (!ids?.length) return
  if (!saved || vs.marked !== saved.mine) saved = { prev: vs.marked, mine: { reason: 'step', nodes: ids, links: [] } }
  else saved = { ...saved, mine: { reason: 'step', nodes: ids, links: [] } }
  vs.mark(saved.mine)
}

export function clearStepHighlight(): void {
  if (!saved) return
  const vs = useViewStore.getState()
  if (vs.marked === saved.mine) vs.mark(saved.prev)
  saved = null
}

interface Props {
  run: MachineRun
  index: number
  step: RunStep | undefined
  def: MachineStep | undefined
  produced: string[] | undefined
  nameOf: (id: string) => string
  undo: UndoEntry | undefined
  canAct: boolean
  onAnswer: () => void
  onUndo: (seq: number) => void
}

/** Una fila del panel de ejecución: número con su color, nombre, estado, recuentos y acciones del paso. */
export function RunStepRow({ run, index, step, def, produced, nameOf, undo, canAct, onAnswer, onUndo }: Props) {
  const { t } = useTranslation()
  const typeOf = useTypeName()
  const view = stepView(run, index, step)
  const { Icon, cls } = STEP_ICON[view]
  const kind = def ? stepKind(def) : (step?.kind ?? 'unknown')
  const txt = stepText(t, def, kind, nameOf, typeOf)
  const lit = produced && produced.length > 0
  return (
    <li
      tabIndex={lit ? 0 : undefined}
      aria-label={lit ? t('machines.panel.step_label', { n: index + 1, name: txt.name, status: t(`machines.step_status.${view}`) }) : undefined}
      onMouseEnter={lit ? () => highlightStep(produced) : undefined}
      onMouseLeave={lit ? clearStepHighlight : undefined}
      onFocus={lit ? () => highlightStep(produced) : undefined}
      onBlur={lit ? (e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && clearStepHighlight() : undefined}
      className="flex flex-wrap items-start gap-x-s2 gap-y-s1 px-s3 py-s2 text-14 outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent"
    >
      <StepNumber index={index} />
      <span className="min-w-0 flex-1">
        <span className="block break-words">{txt.name}</span>
        {txt.detail && <span className="block break-words font-mono text-12 text-ink-2">{txt.detail}</span>}
        <span className="flex flex-wrap gap-x-s3 text-13 text-ink-2">
          {step && step.inputs !== null && step.outputs !== null ? (
            <span>{t('machines.panel.io', { inputs: step.inputs, outputs: step.outputs })}</span>
          ) : step && step.outputs !== null ? (
            <span>{t('machines.panel.outputs', { count: step.outputs })}</span>
          ) : null}
          {Boolean(step?.cached) && <span className="text-warn">{t('machines.panel.cached', { count: step!.cached })}</span>}
          {Boolean(step?.failed) && <span className="text-err">{t('machines.panel.failed', { count: step!.failed })}</span>}
          {step?.note && <span>{step.note}</span>}
        </span>
      </span>
      <span className="inline-flex shrink-0 items-center gap-s1 text-13">
        <Icon size={16} strokeWidth={1.75} aria-hidden className={cls} />
        <span className="text-ink-2">{t(`machines.step_status.${view}`)}</span>
      </span>
      {view === 'waiting' && canAct && (
        <Button variant="primary" onClick={onAnswer}>
          {t('machines.panel.answer')}
        </Button>
      )}
      {undo && step && canAct && (
        <Button variant="secondary" disabled={undo.used} onClick={() => onUndo(step.seq)}>
          <Undo2 size={16} strokeWidth={1.75} aria-hidden />
          {undo.used ? t('machines.panel.undone') : t('machines.panel.undo', { count: undo.count })}
        </Button>
      )}
    </li>
  )
}
