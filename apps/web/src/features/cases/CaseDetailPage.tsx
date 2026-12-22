import { useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Pencil, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { Alert } from '@/ui/Alert'
import { Badge } from '@/ui/Badge'
import { Button } from '@/ui/Button'
import { Page, Panel } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { useMe } from '@/features/auth/useAuth'
import { CaseAgentAccess } from './CaseAgentAccess'
import { getCase } from './api'
import { DeleteCaseDialog } from './DeleteCaseDialog'
import { StatusBadge } from './StatusBadge'
import { GraphsSection } from './GraphsSection'
import { MembersSection } from './MembersSection'
import { canEditCase, canManageCase } from './permissions'

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-s1 py-s1 sm:grid-cols-[12rem_1fr]">
      <dt className="text-13 text-ink-2">{label}</dt>
      <dd className="min-w-0 whitespace-pre-wrap break-words">{children}</dd>
    </div>
  )
}

export function CaseDetailPage() {
  const { id = '' } = useParams()
  const { t } = useTranslation()
  const role = useMe().data?.role
  const c = useQuery({ queryKey: ['case', id], queryFn: () => getCase(id) })
  const [confirmOpen, setConfirmOpen] = useState(false)

  if (c.isError) {
    return (
      <Page title={t('cases.title')}>
        <Alert>{errorText(t, c.error)}</Alert>
      </Page>
    )
  }
  if (!c.data) return <Page title={t('cases.title')}>{t('common.loading')}</Page>
  const data = c.data
  const edit = canEditCase(data, role)
  const manage = canManageCase(data, role)

  return (
    <Page
      title={data.name}
      actions={
        <div className="flex flex-wrap gap-s2">
          {edit && (
            <Link
              to={`/cases/${id}/edit`}
              className="inline-flex min-h-[44px] items-center gap-s2 rounded-md border border-line-strong bg-panel px-s3 text-14 font-medium hover:bg-panel-2 pointer-fine:h-8 pointer-fine:min-h-0"
            >
              <Pencil size={16} strokeWidth={1.75} aria-hidden />
              {t('common.edit')}
            </Link>
          )}
          {manage && (
            <Button variant="danger" onClick={() => setConfirmOpen(true)}>
              <Trash2 size={16} strokeWidth={1.75} aria-hidden />
              {t('cases.delete')}
            </Button>
          )}
        </div>
      }
    >
      <Panel title={t('cases.data')}>
        <dl>
          <Row label={t('cases.fields.status')}>
            <StatusBadge status={data.status} />
          </Row>
          <Row label={t('cases.fields.description')}>{data.description || t('common.none')}</Row>
          <Row label={t('cases.fields.purpose')}>{data.purpose}</Row>
          <Row label={t('cases.fields.legal_basis')}>{t(`legal_basis.${data.legal_basis}`)}</Row>
          {data.balancing_text && <Row label={t('cases.fields.balancing')}>{data.balancing_text}</Row>}
          <Row label={t('cases.fields.review_date')}>
            <span className="font-mono">{data.review_date ?? t('common.none')}</span>
          </Row>
          <Row label={t('cases.fields.retention_until')}>
            <span className="font-mono">{data.retention_until}</span>
          </Row>
          <Row label={t('cases.fields.tags')}>
            {data.tags.length ? (
              <span className="flex flex-wrap gap-s1">
                {data.tags.map((tag) => (
                  <Badge key={tag}>
                    <span className="font-mono">{tag}</span>
                  </Badge>
                ))}
              </span>
            ) : (
              t('common.none')
            )}
          </Row>
          <Row label={t('cases.agent_access.label')}>
            <CaseAgentAccess caseId={id} value={data.agent_access} canChange={manage} />
          </Row>
          <Row label={t('cases.fields.my_role')}>{data.my_role ? t(`case_role.${data.my_role}`) : t('common.none')}</Row>
        </dl>
      </Panel>
      <GraphsSection caseId={id} canEdit={edit} />
      <MembersSection caseId={id} canManage={manage} />
      <DeleteCaseDialog open={confirmOpen} caseId={id} caseName={data.name} onClose={() => setConfirmOpen(false)} />
    </Page>
  )
}
