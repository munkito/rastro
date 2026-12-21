import './texts'
import { Coins, Crosshair, FileText, ShieldAlert, Workflow } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { RequestReason } from './api'

const ICONS: Record<RequestReason, LucideIcon> = {
  personal_data: ShieldAlert,
  quota: Coins,
  active: Crosshair,
  disclaimer: FileText,
  machine: Workflow,
}

/** Chip de «por qué pide aprobación» (DESIGN_SYSTEM §18): icono y texto, nunca solo color. */
export function AgentReasonChip({ reason }: { reason: RequestReason }) {
  const { t } = useTranslation()
  const Icon = ICONS[reason] ?? ShieldAlert
  return (
    <span className="inline-flex items-center gap-s1 rounded-sm border border-line px-s2 py-px text-12 text-ink">
      <Icon size={14} strokeWidth={1.75} aria-hidden className="shrink-0 text-ink-2" />
      {ICONS[reason] ? t(`agents.requests.reason_${reason}`) : reason}
    </span>
  )
}

/** Lista de chips con su etiqueta para lectores de pantalla. */
export function AgentReasons({ reasons }: { reasons: RequestReason[] }) {
  const { t } = useTranslation()
  if (reasons.length === 0) return null
  return (
    <ul aria-label={t('agents.requests.reasons_label')} className="flex flex-wrap gap-s1">
      {reasons.map((r) => (
        <li key={r}>
          <AgentReasonChip reason={r} />
        </li>
      ))}
    </ul>
  )
}
