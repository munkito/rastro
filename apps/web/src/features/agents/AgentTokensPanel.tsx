import './texts'
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { relativeTime } from '@/features/notifications/describe'
import { useMe } from '@/features/auth/useAuth'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { listTokens, revokeToken, TOKENS_KEY } from './api'
import type { AgentToken } from './api'
import { CreateAgentTokenDialog } from './CreateAgentTokenDialog'
import { ConnectHelp } from './ConnectHelp'
import { agentErrorText } from './format'

const REASONS = new Set(['user', 'admin', 'password_change', 'user_disabled', 'sessions_closed'])

/** Panel «Acceso de agentes (MCP)» de «Mi cuenta» (DESIGN_SYSTEM §18): lista, alta y revocación de tokens. */
export function AgentTokensPanel() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const role = useMe().data?.role
  const list = useQuery({ queryKey: TOKENS_KEY, queryFn: listTokens })
  const [creating, setCreating] = useState(false)
  const [revoking, setRevoking] = useState<AgentToken | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const remove = useMutation({
    mutationFn: (id: string) => revokeToken(id),
    onSuccess: () => {
      if (revoking) setNotice(t('agents.tokens.revoked', { name: revoking.name }))
      setRevoking(null)
      void qc.invalidateQueries({ queryKey: TOKENS_KEY })
      // el botón que abrió el diálogo ya no hace nada útil: el foco vuelve al título del panel
      setTimeout(() => {
        const h = panel.current?.querySelector('h2')
        h?.setAttribute('tabindex', '-1')
        h?.focus()
      }, 0)
    },
  })
  const tokens = list.data?.items ?? null
  const mcpOff = list.data?.mcp_enabled === false
  const abs = (iso: string) => new Date(iso).toLocaleString(i18n.language)
  const k = 'agents.tokens.'
  return (
    <div ref={panel}>
      <Panel
        title={t(`${k}title`)}
        actions={
          <Button variant="primary" disabled={mcpOff} aria-describedby={mcpOff ? 'agent-mcp-off' : undefined} onClick={() => (setNotice(null), setCreating(true))}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t(`${k}new`)}
          </Button>
        }
      >
        <p className="mb-s3 text-14 text-ink-2">{t(`${k}intro`)}</p>
        {mcpOff && (
          <Alert kind="info" className="mb-s3">
            <span id="agent-mcp-off">{t(`${k}mcp_off`)}</span>
          </Alert>
        )}
        {notice && (
          <Alert kind="ok" className="mb-s3">
            {notice}
          </Alert>
        )}
        {list.isLoading && (
          <p role="status" className="text-14 text-ink-2">
            {t('common.loading')}
          </p>
        )}
        {list.isError && <Alert className="mb-s3">{t(`${k}list_error`)}</Alert>}
        {tokens && tokens.length === 0 && <p className="text-14 text-ink-2">{t(`${k}empty`)}</p>}
        {tokens && tokens.length > 0 && (
          <TableWrap label={t(`${k}title`)} cards>
            <thead>
              <tr>
                {(['col_name', 'col_prefix', 'col_scope', 'col_expires', 'col_used', 'col_status'] as const).map((c) => (
                  <th key={c} className={th}>
                    {t(k + c)}
                  </th>
                ))}
                <th className={th}>
                  <span className="sr-only">{t(`${k}col_actions`)}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {tokens.map((tk) => (
                <tr key={tk.id}>
                  <td className={`${td} break-words font-medium`} data-label={t(`${k}col_name`)}>
                    {tk.name}
                  </td>
                  <td className={`${td} break-all font-mono text-13`} data-label={t(`${k}col_prefix`)}>
                    {tk.prefix}…
                  </td>
                  <td className={td} data-label={t(`${k}col_scope`)}>
                    <span className="inline-block rounded-sm border border-line px-s2 py-px text-12">{t(k + 'scope_' + tk.scope)}</span>
                  </td>
                  <td className={`${td} text-13`} data-label={t(`${k}col_expires`)}>
                    <time dateTime={tk.expires_at} title={abs(tk.expires_at)}>
                      {relativeTime(tk.expires_at, i18n.language)}
                    </time>
                  </td>
                  <td className={`${td} text-13`} data-label={t(`${k}col_used`)}>
                    {tk.last_used_at ? (
                      <time dateTime={tk.last_used_at} title={abs(tk.last_used_at)}>
                        {relativeTime(tk.last_used_at, i18n.language)}
                      </time>
                    ) : (
                      t(`${k}never_used`)
                    )}
                  </td>
                  <td className={td} data-label={t(`${k}col_status`)}>
                    <span className={tk.status === 'active' ? 'text-ok' : 'text-ink-2'}>{t(k + 'status_' + tk.status)}</span>
                    {tk.status === 'revoked' && tk.revoked_reason && REASONS.has(tk.revoked_reason) && (
                      <span className="block text-13 text-ink-2">{t(`${k}revoked_reason`, { reason: t(k + 'reason_' + tk.revoked_reason) })}</span>
                    )}
                  </td>
                  <td className={td}>
                    {tk.status === 'active' && (
                      <Button variant="secondary" className="text-err" onClick={() => (remove.reset(), setRevoking(tk))}>
                        {t(`${k}revoke`)}
                        <span className="sr-only"> {tk.name}</span>
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
        <div className="mt-s3">
          <ConnectHelp />
        </div>
        {creating && <CreateAgentTokenDialog role={role} onClose={() => setCreating(false)} onCreated={(n) => setNotice(t(`${k}created`, { name: n }))} />}
        {revoking && (
          <Dialog open title={t(`${k}revoke_title`, { name: revoking.name })} onClose={() => setRevoking(null)} initialFocus={cancel}>
            <p className="mb-s4 text-14">{t(`${k}revoke_text`)}</p>
            {remove.error ? <Alert className="mb-s3">{agentErrorText(t, remove.error)}</Alert> : null}
            <div className="flex justify-end gap-s2">
              <Button ref={cancel} onClick={() => setRevoking(null)}>
                {t('common.cancel')}
              </Button>
              <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate(revoking.id)}>
                {t(`${k}revoke_action`)}
              </Button>
            </div>
          </Dialog>
        )}
      </Panel>
    </div>
  )
}
