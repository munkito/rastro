import { CheckCircle2, CircleDashed, Loader2, PowerOff, TriangleAlert, XCircle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { DatasetState } from './api'

const STATE: Record<DatasetState, { Icon: LucideIcon; cls: string }> = {
  ok: { Icon: CheckCircle2, cls: 'text-ok' },
  stale: { Icon: TriangleAlert, cls: 'text-warn' },
  failed: { Icon: XCircle, cls: 'text-err' },
  off: { Icon: PowerOff, cls: 'text-ink-2' },
  never: { Icon: CircleDashed, cls: 'text-ink-2' },
  running: { Icon: Loader2, cls: 'text-info motion-safe:animate-spin' },
}

/** Estado del conjunto: icono + texto, nunca solo color (DESIGN_SYSTEM §19). */
export function StateChip({ state }: { state: DatasetState }) {
  const { t } = useTranslation()
  const { Icon, cls } = STATE[state] ?? STATE.never
  return (
    <span className="inline-flex items-center gap-s1 rounded-sm border border-line px-s2 py-px text-12">
      <Icon size={16} strokeWidth={1.75} aria-hidden className={cls} />
      {t(`datasets.state.${state in STATE ? state : 'never'}`)}
    </span>
  )
}
