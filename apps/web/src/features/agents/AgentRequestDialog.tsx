import './texts'
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ApiError } from '@/lib/api'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { approveRequest, getRequest, REQUESTS_KEY, rejectRequest } from './api'
import type { AgentRequest } from './api'
import { AgentReasons } from './AgentReasonChip'
import { Countdown } from './Countdown'
import { agentCodeText, agentErrorText, requestName, secondsLeft } from './format'
import { useNow } from './useNow'

/** Cuántas entidades enseña el diálogo como mucho (docs/DESIGN_SYSTEM.md §18). */
export const ENTITY_CAP = 100

export interface Decision {
  /** `error` para lo que no salió bien (también un `failed` al aprobar). */
  kind: 'ok' | 'error'
  text: string
  id: string
}

const box = 'rounded-md border border-line p-s2 text-13'
function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-13 font-medium text-ink-2">{label}</dt>
      <dd className="mt-s1 break-words text-14">{children}</dd>
    </div>
  )
}

function Body({ r }: { r: AgentRequest }) {
  const { t } = useTranslation()
  const k = 'agents.requests.'
  const entities = r.entities ?? []
  const shown = entities.slice(0, ENTITY_CAP)
  const settings = Object.entries(r.settings ?? {})
  const graph = `/cases/${encodeURIComponent(r.case_id)}/graphs/${encodeURIComponent(r.graph_id)}`
  const disclaimers = r.kind === 'machine' ? (r.disclaimers ?? []) : r.disclaimer ? [r.disclaimer] : []
  return (
    <dl className="flex flex-col gap-s3">
      <Row label={t(`${k}run_label`)}>
        <span className="font-medium">{r.kind === 'machine' ? t(`${k}machine_line`, { name: requestName(r) }) : t(`${k}transform_line`, { name: requestName(r), version: r.transform?.version ?? '' })}</span>
        <span className="block text-13 text-ink-2">
          {t(`${k}by_token`, { name: r.token.name })} · <span className="font-mono">{r.token.prefix}…</span>
        </span>
      </Row>
      <Row label={t(`${k}graph`)}>
        <Link to={graph} className="inline-flex min-h-[44px] max-w-full items-center break-all text-ink underline pointer-fine:min-h-6">
          {r.graph_name}
        </Link>
      </Row>
      {r.kind === 'transform' && (
        <Row label={t(`${k}entities`)}>
          <ul tabIndex={0} aria-label={t(`${k}entities`)} className={`${box} max-h-48 list-none overflow-y-auto`}>
            {shown.map((e) => (
              <li key={e.id} className="flex flex-wrap gap-x-s2 py-px">
                <span className="font-mono text-12 text-ink-2">{e.type_id}</span>
                <span className="min-w-0 break-all font-mono">{e.value}</span>
              </li>
            ))}
          </ul>
          {entities.length > ENTITY_CAP && <p className="mt-s1 text-13 text-ink-2">{t(`${k}entities_more`, { count: entities.length })}</p>}
        </Row>
      )}
      {r.kind === 'machine' && (r.confirm_steps ?? []).length > 0 && (
        <Row label={t(`${k}confirm_steps`)}>
          <ul className="list-inside list-disc">
            {(r.confirm_steps ?? []).map((s) => (
              <li key={s.id} className="break-words">
                {s.name}
              </li>
            ))}
          </ul>
        </Row>
      )}
      <Row label={t(`${k}settings`)}>
        {settings.length === 0 ? (
          <span className="text-ink-2">{t(`${k}settings_none`)}</span>
        ) : (
          <ul className="font-mono text-13">
            {settings.map(([key, v]) => (
              <li key={key} className="break-all">
                {key}: {typeof v === 'string' ? v : JSON.stringify(v)}
              </li>
            ))}
          </ul>
        )}
      </Row>
      {r.limit != null && <Row label={t(`${k}limit`)}>{r.limit}</Row>}
      {disclaimers.length > 0 && (
        <Row label={t(`${k}${r.kind === 'machine' ? 'disclaimers' : 'disclaimer'}`)}>
          {disclaimers.map((d) => (
            <p key={d.id} className={`${box} mb-s1 whitespace-pre-wrap break-words`}>
              {d.text}
            </p>
          ))}
        </Row>
      )}
      <Row label={t(`${k}agent_reason`)}>
        {/* texto plano: nunca HTML ni enlaces activos */}
        <p className={`${box} whitespace-pre-wrap break-words text-ink-2`}>{r.reason_text?.trim() ? r.reason_text : t(`${k}agent_reason_none`)}</p>
      </Row>
    </dl>
  )
}

/**
 * Diálogo de aprobación (DESIGN_SYSTEM §18): enseña lo que el servidor congeló al proponer, con el foco inicial en
 * «Rechazar». Si la solicitud caduca con el diálogo abierto, lo cierra con un aviso.
 */
export function AgentRequestDialog({ id, onClose }: { id: string; onClose: (d?: Decision) => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const k = 'agents.requests.'
  const rejectBtn = useRef<HTMLButtonElement>(null)
  const detail = useQuery({ queryKey: [...REQUESTS_KEY, id], queryFn: () => getRequest(id), staleTime: 0, refetchOnWindowFocus: false })
  const r = detail.data
  const pending = r?.status === 'pending'
  const now = useNow(1000, pending)
  const expired = pending && secondsLeft(r.expires_at, now) === 0

  // el foco inicial va a «Rechazar» en cuanto la solicitud está en pantalla (la carga puede ser posterior a la apertura)
  useEffect(() => {
    if (pending) rejectBtn.current?.focus()
  }, [pending, id])
  useEffect(() => {
    if (expired) onClose({ kind: 'error', text: t(`${k}expired_while_open`), id })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo cuando pasa a caducada
  }, [expired])
  const settle = (res: AgentRequest, verb: 'approve' | 'reject') => {
    void qc.invalidateQueries({ queryKey: REQUESTS_KEY })
    if (res.status === 'failed') onClose({ kind: 'error', text: t(`${k}failed_at_approval`, { reason: agentCodeText(t, res.error_code) }), id })
    else onClose({ kind: 'ok', text: t(verb === 'approve' ? `${k}approved_ok` : `${k}rejected_ok`), id })
  }
  const onError = (e: unknown) => {
    if (e instanceof ApiError && e.code === 'request_not_pending') {
      void qc.invalidateQueries({ queryKey: REQUESTS_KEY })
      onClose({ kind: 'error', text: agentErrorText(t, e), id })
    }
  }
  const approve = useMutation({ mutationFn: () => approveRequest(id), onSuccess: (x) => settle(x, 'approve'), onError })
  const reject = useMutation({ mutationFn: () => rejectRequest(id), onSuccess: (x) => settle(x, 'reject'), onError })
  const busy = approve.isPending || reject.isPending
  const failure = approve.error ?? reject.error
  const title = r ? t(r.kind === 'machine' ? `${k}dialog_title_machine` : `${k}dialog_title_transform`, { name: requestName(r) }) : t(`${k}title`)
  return (
    <Dialog open wide title={title} onClose={() => onClose()} initialFocus={rejectBtn}>
      {detail.isLoading && (
        <p role="status" className="text-14 text-ink-2">
          {t(`${k}dialog_loading`)}
        </p>
      )}
      {detail.isError && <Alert>{t(`${k}dialog_error`)}</Alert>}
      {r && (
        <div className="flex flex-col gap-s3">
          <div className="flex flex-wrap items-center justify-between gap-s2">
            <AgentReasons reasons={r.reasons} />
            {pending ? <Countdown expiresAt={r.expires_at} now={now} announce /> : <span className="text-14 font-medium">{t(`${k}status_${r.status}`)}</span>}
          </div>
          {r.status === 'failed' && <Alert>{agentCodeText(t, r.error_code)}</Alert>}
          <Body r={r} />
          {pending && <p className="text-13 text-ink-2">{t(`${k}approve_note`)}</p>}
          {failure && !(failure instanceof ApiError && failure.code === 'request_not_pending') ? <Alert>{agentErrorText(t, failure)}</Alert> : null}
        </div>
      )}
      <div className="mt-s4 flex flex-wrap justify-end gap-s2">
        {pending || !r ? (
          <>
            <Button ref={rejectBtn} disabled={!pending || busy} loading={reject.isPending} onClick={() => reject.mutate()}>
              {t(`${k}reject`)}
            </Button>
            <Button variant="primary" disabled={!pending || expired || reject.isPending} loading={approve.isPending} onClick={() => approve.mutate()}>
              {t(`${k}approve`)}
            </Button>
          </>
        ) : (
          <Button variant="primary" onClick={() => onClose()}>
            {t(`${k}close`)}
          </Button>
        )}
      </div>
    </Dialog>
  )
}
