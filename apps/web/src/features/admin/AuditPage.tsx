import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput } from '@/ui/Field'
import { Page, Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { listCases } from '@/features/cases/api'
import { AUDIT_ACTIONS, listAudit } from './api'

const PAGE = 50

export function AuditPage() {
  const { t } = useTranslation()
  const [action, setAction] = useState('')
  const [caseId, setCaseId] = useState('')
  // Pila de cursores: el último elemento es el before_id de la página actual.
  const [cursors, setCursors] = useState<Array<number | string | undefined>>([undefined])
  const before = cursors[cursors.length - 1]

  const cases = useQuery({ queryKey: ['cases'], queryFn: listCases })
  const audit = useQuery({
    queryKey: ['audit', action, caseId, before],
    queryFn: () =>
      listAudit({
        limit: PAGE,
        ...(action ? { action } : {}),
        ...(caseId ? { case_id: caseId } : {}),
        ...(before !== undefined ? { before_id: before } : {}),
      }),
  })
  const rows = audit.data ?? []
  const last = rows[rows.length - 1]
  const reset = () => setCursors([undefined])

  return (
    <Page title={t('audit.title')}>
      <Panel>
        <div className="grid gap-s4 sm:grid-cols-2">
          <SelectInput label={t('audit.action')} value={action} onChange={(e) => (setAction(e.target.value), reset())}>
            <option value="">{t('audit.all')}</option>
            {AUDIT_ACTIONS.map((a) => (
              <option key={a} value={a}>
                {a}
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
                <td className={`${td} font-mono`} data-label={t('audit.actor')}>{r.actor ?? r.actor_kind}</td>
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
