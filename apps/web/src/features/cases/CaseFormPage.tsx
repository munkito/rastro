import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert } from '@/ui/Alert'
import { Page } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { createCase, getCase, updateCase } from './api'
import { CaseForm } from './CaseForm'
import { emptyCase, fromCase } from './schema'

export function CaseFormPage() {
  const { id } = useParams()
  const { t } = useTranslation()
  const nav = useNavigate()
  const qc = useQueryClient()
  const existing = useQuery({ queryKey: ['case', id], queryFn: () => getCase(id!), enabled: Boolean(id) })

  const save = useMutation({
    mutationFn: (input: Parameters<typeof createCase>[0]) => (id ? updateCase(id, input) : createCase(input)),
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: ['cases'] })
      qc.setQueryData(['case', c.id], c)
      nav(`/cases/${c.id}`)
    },
  })

  if (id && existing.isError) {
    return (
      <Page title={t('cases.edit_title')}>
        <Alert>{errorText(t, existing.error)}</Alert>
      </Page>
    )
  }
  if (id && !existing.data) return <Page title={t('cases.edit_title')}>{t('common.loading')}</Page>

  return (
    <Page title={id ? t('cases.edit_title') : t('cases.new_title')}>
      <div className="max-w-2xl">
        <CaseForm
          initial={existing.data ? fromCase(existing.data) : emptyCase}
          submitLabel={id ? t('common.save') : t('cases.create')}
          pending={save.isPending}
          error={save.error}
          onSubmit={(input) => save.mutate(input)}
          onCancel={() => nav(id ? `/cases/${id}` : '/cases')}
        />
      </div>
    </Page>
  )
}
