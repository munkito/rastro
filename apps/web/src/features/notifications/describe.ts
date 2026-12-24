import type { TFunction } from 'i18next'
import { safeText } from '@/lib/safeText'
import type { AppNotification } from './api'

const KINDS = new Set(['schedule_diff', 'schedule_skipped', 'schedule_stopped', 'prompt_pending', 'trigger_throttled', 'trigger_disabled', 'trigger_skipped', 'machine_failed', 'schedule_machine_changed', 'trigger_machine_changed', 'agent_request', 'retention_warning'])
const REASONS = new Set(['legal_basis', 'access_lost', 'input_missing', 'machine_missing', 'machine_unavailable', 'disclaimer_required', 'cron_invalid'])
const SKIPPED_REASONS = new Set(['resumed', 'lagging'])

/** Texto en llano de un aviso. Nunca lleva valores de entidades: solo el nombre de la machine y recuentos. */
export function notificationText(t: TFunction, n: AppNotification, nameOf: (ref: string | undefined) => string): string {
  if (!KINDS.has(n.kind)) return t('notifications.kind.unknown')
  const p = n.payload ?? {}
  if (n.kind === 'agent_request') {
    const safe = (v: string) => safeText(v).text // el nombre lo puede influir un agente (§18)
    if (p.kind === 'machine') return t('notifications.kind.agent_request_machine', { name: safe(p.transform_name ?? nameOf(p.machine_ref)) })
    return t('notifications.kind.agent_request', { name: safe(p.transform_name ?? p.transform_id ?? t('notifications.a_transform')), count: p.entity_count ?? 0 })
  }
  if (n.kind === 'retention_warning') {
    const date = (iso?: string) => (iso && /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso : '—')
    const key = (p.days_left ?? 0) > 0 ? 'retention_warning' : 'retention_expired'
    return t(`notifications.kind.${key}`, { count: p.days_left ?? 0, until: date(p.retention_until), purge: date(p.purge_on) })
  }
  const reason =
    n.kind === 'machine_failed'
      ? t(`machines.error.${p.code ?? 'unknown'}`, { defaultValue: t('machines.error.unknown') })
      : n.kind === 'trigger_skipped'
        ? t(`notifications.skipped_reason.${p.reason && SKIPPED_REASONS.has(p.reason) ? p.reason : 'other'}`)
        : p.reason && REASONS.has(p.reason)
          ? t(`notifications.reason.${p.reason}`)
          : t('notifications.reason.other')
  return t(`notifications.kind.${n.kind}`, {
    name: nameOf(p.machine_ref),
    reason,
    limit: p.limit ?? '—',
    skipped: p.counts?.skipped ?? p.skipped_ops ?? 0,
    new: t('notifications.diff_new', { count: p.counts?.new ?? 0 }),
    gone: t('notifications.diff_gone', { count: p.counts?.gone ?? 0 }),
  })
}

/** Enlace al grafo (y a la ejecución, si la hay). Necesita `case_id`; sin él, el aviso no enlaza. */
export function notificationLink(n: AppNotification): string | null {
  const p = n.payload
  // la solicitud del agente abre su diálogo de aprobación (docs/api/F7.md §2.3)
  if (n.kind === 'agent_request') return p?.request_id ? `/agent-requests?request=${encodeURIComponent(p.request_id)}` : null
  // el aviso de retención abre el caso, donde se prorroga (F8-02)
  if (n.kind === 'retention_warning') return p?.case_id ? `/cases/${encodeURIComponent(p.case_id)}` : null
  if (!p?.case_id || !p.graph_id) return null
  const base = `/cases/${encodeURIComponent(p.case_id)}/graphs/${encodeURIComponent(p.graph_id)}`
  return p.machine_run_id ? `${base}?machine_run=${encodeURIComponent(p.machine_run_id)}` : base
}

/** Qué hace el enlace de un aviso: responder, ver la ejecución o abrir el grafo (clave de `notifications.*`). */
export function notificationAction(n: AppNotification): 'answer' | 'view_run' | 'open' | 'review' {
  if (n.kind === 'agent_request' || n.kind === 'retention_warning') return 'review'
  if (!n.payload?.machine_run_id) return 'open'
  return n.kind === 'prompt_pending' ? 'answer' : n.kind === 'machine_failed' ? 'view_run' : 'open'
}

/** «hace 5 min», «ayer»… */
export function relativeTime(iso: string, locale: string, now = Date.now()): string {
  const secs = Math.round((new Date(iso).getTime() - now) / 1000)
  const f = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
  const abs = Math.abs(secs)
  if (abs < 60) return f.format(0, 'second')
  if (abs < 3600) return f.format(Math.round(secs / 60), 'minute')
  if (abs < 86_400) return f.format(Math.round(secs / 3600), 'hour')
  return f.format(Math.round(secs / 86_400), 'day')
}
