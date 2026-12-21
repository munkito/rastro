/** Icono y color de cada estado (DESIGN_SYSTEM §17.2): siempre van con su texto, nunca solos. */
import { Ban, Check, CheckCircle2, Circle, Clock, Hourglass, Loader2, MessageCircleQuestion, MinusCircle, Pause, XCircle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { MachineRun, RunStatus, RunStep } from './api'

const SPIN = 'text-accent motion-safe:animate-spin'

export const RUN_ICON: Record<RunStatus, { Icon: LucideIcon; cls: string }> = {
  queued: { Icon: Clock, cls: 'text-ink-2' },
  running: { Icon: Loader2, cls: SPIN },
  paused: { Icon: Pause, cls: 'text-ink-2' },
  waiting_user: { Icon: MessageCircleQuestion, cls: 'text-warn' },
  waiting_capacity: { Icon: Hourglass, cls: 'text-ink-2' },
  done: { Icon: CheckCircle2, cls: 'text-ok' },
  error: { Icon: XCircle, cls: 'text-err' },
  cancelled: { Icon: Ban, cls: 'text-ink-2' },
}

export type StepView = 'pending' | 'running' | 'done' | 'no_inputs' | 'error' | 'skipped' | 'waiting'

export const STEP_ICON: Record<StepView, { Icon: LucideIcon; cls: string }> = {
  pending: { Icon: Circle, cls: 'text-ink-2' },
  running: { Icon: Loader2, cls: SPIN },
  done: { Icon: Check, cls: 'text-ok' },
  no_inputs: { Icon: MinusCircle, cls: 'text-ink-2' },
  error: { Icon: XCircle, cls: 'text-err' },
  skipped: { Icon: Ban, cls: 'text-ink-2' },
  waiting: { Icon: MessageCircleQuestion, cls: 'text-warn' },
}

const KNOWN: Record<string, StepView> = {
  pending: 'pending', queued: 'pending', running: 'running', done: 'done', no_inputs: 'no_inputs', empty: 'no_inputs',
  error: 'error', skipped: 'skipped', cancelled: 'skipped', waiting: 'waiting', waiting_user: 'waiting',
}

/** Estado que se ve de la fila del paso `index`, con lo que se sabe de la ejecución. */
export function stepView(run: MachineRun, index: number, step: RunStep | undefined): StepView {
  const waiting = run.status === 'waiting_user' && run.step_index === index && step?.status !== 'done'
  if (waiting) return 'waiting'
  if (step) {
    const v = KNOWN[step.status]
    if (v) return v === 'running' && (run.status === 'cancelled' || run.status === 'error') ? 'skipped' : v
    return step.finished_at ? 'done' : 'running'
  }
  if (run.status === 'cancelled' || run.status === 'error') return 'skipped'
  return 'pending'
}

/** `mm:ss` o `h:mm:ss`. */
export function elapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  const two = (n: number) => String(n).padStart(2, '0')
  const h = Math.floor(s / 3600)
  return h ? `${h}:${two(Math.floor((s % 3600) / 60))}:${two(s % 60)}` : `${two(Math.floor(s / 60))}:${two(s % 60)}`
}
