import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
import { cn } from '@/ui/cn'
import { listRequests, REQUESTS_KEY, REQUESTS_POLL_MS } from './api'

const link = ({ isActive }: { isActive: boolean }) =>
  cn('inline-flex h-full items-center gap-s1 whitespace-nowrap border-b-2 px-s2 text-14 hover:bg-panel-2', isActive ? 'border-accent text-ink' : 'border-transparent text-ink-2')

/** Enlace del menú a «Solicitudes del agente», con el número de pendientes (el mismo sondeo que la página). */
export function AgentRequestsNavLink() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: REQUESTS_KEY, queryFn: () => listRequests(), refetchInterval: REQUESTS_POLL_MS, retry: false })
  const n = typeof q.data?.pending === 'number' ? q.data.pending : 0
  return (
    <NavLink to="/agent-requests" className={link} aria-label={n > 0 ? t('nav.agent_requests_pending', { count: n }) : undefined}>
      {t('nav.agent_requests')}
      {n > 0 && (
        <span aria-hidden className="min-w-4 rounded-full bg-accent px-1 text-center text-12 font-semibold leading-4 text-accent-ink">
          {n > 99 ? '99+' : n}
        </span>
      )}
    </NavLink>
  )
}
