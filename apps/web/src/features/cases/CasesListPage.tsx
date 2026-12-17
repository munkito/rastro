import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Alert } from '@/ui/Alert'
import { Page, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { canCreateCase, useMe } from '@/features/auth/useAuth'
import { listCases } from './api'
import { StatusBadge } from './StatusBadge'

const linkBtn =
  'inline-flex min-h-[44px] items-center gap-s2 rounded-md bg-accent px-s3 text-14 font-medium text-accent-ink hover:brightness-110 pointer-fine:h-8 pointer-fine:min-h-0'

export function CasesListPage() {
  const { t } = useTranslation()
  const me = useMe().data
  const cases = useQuery({ queryKey: ['cases'], queryFn: listCases })

  return (
    <Page
      title={t('cases.title')}
      actions={
        canCreateCase(me?.role) && (
          <Link to="/cases/new" className={linkBtn}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('cases.new')}
          </Link>
        )
      }
    >
      {cases.isError && <Alert>{errorText(t, cases.error)}</Alert>}
      {cases.isPending && <p>{t('common.loading')}</p>}
      {cases.data && cases.data.length === 0 && <p className="text-ink-2">{t('cases.empty')}</p>}
      {cases.data && cases.data.length > 0 && (
        <TableWrap label={t('cases.title')} cards>
          <thead>
            <tr>
              <th className={th}>{t('cases.fields.name')}</th>
              <th className={th}>{t('cases.fields.status')}</th>
              <th className={th}>{t('cases.fields.legal_basis')}</th>
              <th className={th}>{t('cases.fields.retention_until')}</th>
              <th className={th}>{t('cases.fields.my_role')}</th>
            </tr>
          </thead>
          <tbody>
            {cases.data.map((c) => (
              <tr key={c.id}>
                <td className={td} data-label={t('cases.fields.name')}>
                  <Link to={`/cases/${c.id}`} className="inline-flex min-h-[44px] items-center font-medium text-accent underline-offset-2 hover:underline pointer-fine:min-h-0">
                    {c.name}
                  </Link>
                </td>
                <td className={td} data-label={t('cases.fields.status')}>
                  <StatusBadge status={c.status} />
                </td>
                <td className={td} data-label={t('cases.fields.legal_basis')}>{t(`legal_basis.${c.legal_basis}`)}</td>
                <td className={`${td} font-mono`} data-label={t('cases.fields.retention_until')}>{c.retention_until}</td>
                <td className={td} data-label={t('cases.fields.my_role')}>{c.my_role ? t(`case_role.${c.my_role}`) : t('common.none')}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Page>
  )
}
