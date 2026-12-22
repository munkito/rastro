import './texts'
import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { relativeTime } from '@/features/notifications/describe'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Page, Panel } from '@/ui/Page'
import { listRequests, REQUESTS_KEY, REQUESTS_POLL_MS } from './api'
import type { AgentRequest } from './api'
import { AgentReasons } from './AgentReasonChip'
import { AgentRequestDialog } from './AgentRequestDialog'
import type { Decision } from './AgentRequestDialog'
import { Countdown } from './Countdown'
import { requestSummary } from './format'
import { useNow } from './useNow'

function Item({ r, now, onOpen }: { r: AgentRequest; now: number; onOpen: () => void }) {
  const { t, i18n } = useTranslation()
  const k = 'agents.requests.'
  const pending = r.status === 'pending'
  const summary = requestSummary(t, r)
  return (
    <li className="flex flex-col gap-s2 py-s3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0 flex-1">
        <p className="break-words font-medium">{summary}</p>
        <p className="mt-s1 break-words text-13 text-ink-2">
          {t(`${k}by_token`, { name: r.token.name })} · <span className="font-mono">{r.token.prefix}…</span>
        </p>
        <div className="mt-s1 flex flex-wrap items-center gap-x-s3 gap-y-s1 text-13">
          {pending ? (
            <Countdown expiresAt={r.expires_at} now={now} />
          ) : (
            <>
              <span className="font-medium">{r.auto ? t(`${k}status_auto`) : t(`${k}status_${r.status}`)}</span>
              <time dateTime={r.decided_at ?? r.created_at} className="text-ink-2">
                {relativeTime(r.decided_at ?? r.created_at, i18n.language)}
              </time>
            </>
          )}
        </div>
        {pending && (
          <div className="mt-s2">
            <AgentReasons reasons={r.reasons} />
          </div>
        )}
      </div>
      <Button variant={pending ? 'primary' : 'secondary'} data-request={r.id} aria-label={t(pending ? `${k}review_name` : `${k}view_name`, { what: summary })} onClick={onOpen}>
        {t(pending ? `${k}review` : `${k}view`)}
      </Button>
    </li>
  )
}

/** Página «Solicitudes del agente» (DESIGN_SYSTEM §18): pendientes primero y, debajo, el historial. */
export function AgentRequestsPage() {
  const { t } = useTranslation()
  const k = 'agents.requests.'
  const [params, setParams] = useSearchParams()
  // `?request=` (la campana y la lista) o `?id=` (el `approve_url` que el MCP da al agente, docs/api/F7-mcp.md §4.6)
  const open = params.get('request') ?? params.get('id')
  const [decision, setDecision] = useState<Decision | null>(null)
  const list = useQuery({ queryKey: REQUESTS_KEY, queryFn: () => listRequests(), refetchInterval: REQUESTS_POLL_MS })
  const items = Array.isArray(list.data?.items) ? list.data!.items : []
  const pending = items.filter((r) => r.status === 'pending')
  const history = items.filter((r) => r.status !== 'pending')
  const now = useNow(1000, pending.length > 0)
  const alertRef = useRef<HTMLDivElement>(null)
  const close = (d?: Decision) => {
    const next = new URLSearchParams(params)
    next.delete('request')
    next.delete('id')
    setParams(next, { replace: true })
    if (d) setDecision(d)
  }
  // tras decidir, el foco vuelve a la fila de la solicitud (ya en el historial) o, si no está, al aviso
  useEffect(() => {
    if (!decision || open) return
    const row = document.querySelector<HTMLElement>(`[data-request="${CSS.escape(decision.id)}"]`)
    ;(row ?? alertRef.current)?.focus()
  }, [decision, open, list.dataUpdatedAt])
  return (
    <Page title={t(`${k}title`)}>
      <p className="mb-s4 text-14 text-ink-2">{t(`${k}intro`)}</p>
      {decision && (
        <div ref={alertRef} tabIndex={-1} className="mb-s3 outline-none">
          <Alert kind={decision.kind === 'ok' ? 'ok' : 'error'}>{decision.text}</Alert>
        </div>
      )}
      {list.isError && <Alert className="mb-s3">{t(`${k}load_error`)}</Alert>}
      <Panel title={t(`${k}pending_title`)}>
        {list.isLoading && (
          <p role="status" className="text-14 text-ink-2">
            {t('common.loading')}
          </p>
        )}
        {list.data && pending.length === 0 && <p className="text-14 text-ink-2">{t(`${k}pending_empty`)}</p>}
        <ul className="divide-y divide-line">
          {pending.map((r) => (
            <Item key={r.id} r={r} now={now} onOpen={() => setParams({ request: r.id }, { replace: true })} />
          ))}
        </ul>
      </Panel>
      <Panel title={t(`${k}history_title`)}>
        {list.data && history.length === 0 && <p className="text-14 text-ink-2">{t(`${k}history_empty`)}</p>}
        <ul className="divide-y divide-line">
          {history.map((r) => (
            <Item key={r.id} r={r} now={now} onOpen={() => setParams({ request: r.id }, { replace: true })} />
          ))}
        </ul>
      </Panel>
      {open && <AgentRequestDialog id={open} onClose={close} />}
    </Page>
  )
}
