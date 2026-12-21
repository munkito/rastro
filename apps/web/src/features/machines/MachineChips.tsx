import './texts'
import { CalendarClock, Footprints, Lock, ShieldAlert, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '@/lib/api'
import type { TransformInfo } from '@/features/transforms/api'

const chip = 'inline-flex items-center gap-s1 rounded-sm border border-line px-s1 text-12'

/** Todos los transforms activos, por id (para nombres y requisitos de los pasos). */
export function useTransformIndex() {
  const q = useQuery({ queryKey: ['transforms', 'all'], queryFn: () => api<TransformInfo[]>('/transforms'), staleTime: 60_000 })
  const byId = new Map((Array.isArray(q.data) ? q.data : []).filter((t) => typeof t?.id === 'string').map((t) => [t.id, t]))
  return { byId, nameOf: (id: string) => byId.get(id)?.display_name ?? id }
}

export interface Requirements {
  key: boolean
  active: boolean
  personal: boolean
  trigger?: boolean
  schedule?: boolean
}

export function requirementsOf(ids: string[], byId: Map<string, TransformInfo>): Requirements {
  const ts = ids.map((id) => byId.get(id)).filter((t): t is TransformInfo => Boolean(t))
  return { key: ts.some((t) => t.requires_api_key), active: ts.some((t) => t.active), personal: ts.some((t) => t.personal_data) }
}

function Chip({ Icon, text, long, warn }: { Icon: LucideIcon; text: string; long: string; warn?: boolean }) {
  return (
    <span className={`${chip} ${warn ? 'text-warn' : 'text-ink-2'}`}>
      <Icon size={14} strokeWidth={1.75} aria-hidden />
      <span aria-hidden>{text}</span>
      <span className="sr-only">{long}</span>
    </span>
  )
}

/** Chips de requisitos de una machine o un paso (DESIGN_SYSTEM §17.2), siempre con icono y texto. */
export function MachineChips({ req }: { req: Requirements }) {
  const { t } = useTranslation()
  if (!req.key && !req.active && !req.personal && !req.trigger && !req.schedule) return null
  return (
    <span className="inline-flex flex-wrap items-center gap-s1">
      {req.active && <Chip Icon={Footprints} text={t('machines.chip.active')} long={t('machines.chip.active_long')} warn />}
      {req.key && <Chip Icon={Lock} text={t('machines.chip.key')} long={t('machines.chip.key_long')} />}
      {req.personal && <Chip Icon={ShieldAlert} text={t('machines.chip.personal')} long={t('machines.chip.personal_long')} warn />}
      {req.trigger && <Chip Icon={Zap} text={t('machines.chip.trigger')} long={t('machines.chip.trigger_long')} />}
      {req.schedule && <Chip Icon={CalendarClock} text={t('machines.chip.schedule')} long={t('machines.chip.schedule_long')} />}
    </span>
  )
}
