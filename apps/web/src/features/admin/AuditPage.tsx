import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput } from '@/ui/Field'
import { Page, Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { listCases } from '@/features/cases/api'
import { AUDIT_ACTIONS, listAudit } from './api'

const PAGE = 50
const ACTOR_KINDS = ['user', 'agent', 'system'] as const

/** Nombre del token con el que actuó un agente (`details.agent.token_name`, docs/api/F7.md §4). */
function agentToken(details: unknown): string | null {
  const a = (details as { agent?: { token_name?: unknown } } | null)?.agent
  return typeof a?.token_name === 'string' ? a.token_name : null
}

export function AuditPage() {
  const { t } = useTranslation()
  const [action, setAction] = useState('')
  const [caseId, setCaseId] = useState('')
  const [kind, setKind] = useState('')
  // Pila de cursores: el último elemento es el before_id de la página actual.
  const [cursors, setCursors] = useState<Array<number | string | undefined>>([undefined])
  const before = cursors[cursors.length - 1]

  const cases = useQuery({ queryKey: ['cases'], queryFn: listCases })
  const audit = useQuery({
    queryKey: ['audit', action, caseId, kind, before],
    queryFn: () =>
      listAudit({
        limit: PAGE,
        ...(action ? { action } : {}),
        ...(caseId ? { case_id: caseId } : {}),
        ...(kind ? { actor_kind: kind } : {}),
        ...(before !== undefined ? { before_id: before } : {}),
      }),
  })
  const rows = audit.data ?? []
  const last = rows[rows.length - 1]
  const reset = () => setCursors([undefined])
  // la descarga lleva los mismos filtros que la lista, sin la página: sale desde la entrada más reciente (F8-04)
  const exportHref = (format: 'csv' | 'jsonl') => {
    const q = new URLSearchParams({ format })
    if (action) q.set('action', action)
    if (caseId) q.set('case_id', caseId)
    if (kind) q.set('actor_kind', kind)
    return `/api/audit/export?${q.toString()}`
  }
  const exportLink =
    'inline-flex items-center justify-center gap-s2 rounded-md border border-line-strong bg-panel px-s3 text-14 font-medium text-ink hover:bg-panel-2 active:bg-line min-h-[44px] pointer-fine:min-h-0 pointer-fine:h-8'
  const actions = (
    <div className="flex flex-wrap gap-s2">
      <a className={exportLink} href={exportHref('csv')} download>
        <Download size={16} strokeWidth={1.75} aria-hidden />
        {t('audit.export_csv')}
      </a>
      <a className={exportLink} href={exportHref('jsonl')} download>
        <Download size={16} strokeWidth={1.75} aria-hidden />
        {t('audit.export_jsonl')}
      </a>
    </div>
  )

  return (
    <Page title={t('audit.title')} actions={actions}>
      <Panel>
        <div className="grid gap-s4 sm:grid-cols-3">
          <SelectInput label={t('audit.action')} value={action} onChange={(e) => (setAction(e.target.value), reset())}>
            <option value="">{t('audit.all')}</option>
            {AUDIT_ACTIONS.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </SelectInput>
          <SelectInput label={t('audit.actor_kind')} value={kind} onChange={(e) => (setKind(e.target.value), reset())}>
            <option value="">{t('audit.all')}</option>
            {ACTOR_KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`audit.kind_${k}`)}
              </option>
            ))}
          </SelectInput>
          <SelectInput label={t('audit.case')} value={caseId} onChange={(e) => (setCaseId(e.target.value), reset())}>
            <option value="">{t('audit.all')}</option>
            {cases.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectInput>
        </div>
        <p className="mt-s3 text-13 text-ink-2">{t('audit.export_hint')}</p>
      </Panel>
      {audit.isError && <Alert>{errorText(t, audit.error)}</Alert>}
      {audit.isPending && <p>{t('common.loading')}</p>}
      {audit.data && rows.length === 0 && <p className="text-ink-2">{t('audit.empty')}</p>}
      {rows.length > 0 && (
        <TableWrap label={t('audit.title')} cards>
          <thead>
            <tr>
              <th className={th}>{t('audit.when')}</th>
              <th className={th}>{t('audit.actor')}</th>
              <th className={th}>{t('audit.action')}</th>
              <th className={th}>{t('audit.target')}</th>
              <th className={th}>{t('audit.details')}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className={`${td} sm:whitespace-nowrap font-mono text-13`} data-label={t('audit.when')}>{r.at.replace('T', ' ').slice(0, 19)}</td>
                <td className={`${td} font-mono`} data-label={t('audit.actor')}>{r.actor_kind === 'agent' ? (
                    <span className="inline-flex flex-wrap items-center gap-s1">
                      <span className="rounded-sm border border-line px-s2 py-px font-sans text-12">{t('audit.kind_agent')}</span>
                      <span className="break-all text-13">{agentToken(r.details) ?? r.actor}</span>
                    </span>
                  ) : (
                    (r.actor ?? r.actor_kind)
                  )}
                </td>
                <td className={`${td} font-mono`} data-label={t('audit.action')}>{r.action}</td>
                <td className={`${td} break-words sm:break-all font-mono text-13`} data-label={t('audit.target')}>{r.target ?? t('common.none')}</td>
                <td className={`${td} break-words sm:break-all font-mono text-13`} data-label={t('audit.details')}>{r.details ? JSON.stringify(r.details) : ''}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
      <nav aria-label={t('audit.pagination')} className="mt-s3 flex items-center gap-s2">
        <Button disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
          <ChevronLeft size={16} strokeWidth={1.75} aria-hidden />
          {t('audit.newer')}
        </Button>
        <Button disabled={rows.length < PAGE || !last} onClick={() => last && setCursors((c) => [...c, last.id])}>
          {t('audit.older')}
          <ChevronRight size={16} strokeWidth={1.75} aria-hidden />
        </Button>
      </nav>
    </Page>
  )
}
